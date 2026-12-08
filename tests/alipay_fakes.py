"""测试专用的支付宝假网关与密钥工具：现场生成 RSA 密钥，绝不请求真实支付宝。"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from lottery_luck.alipay import GatewayResponse, sign_content

TEST_APP_ID = "2021000000000001"
TEST_SELLER_ID = "2088000000000001"


def generate_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def private_pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


def public_pem(key: rsa.RSAPrivateKey) -> str:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def bare_base64(pem: str) -> str:
    """支付宝开放平台下载的密钥格式：无 PEM 头尾、无换行的 Base64。"""
    return "".join(line for line in pem.splitlines() if not line.startswith("-----"))


def sign(key: rsa.RSAPrivateKey, content: str) -> str:
    signature = key.sign(content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


def verify(key: rsa.RSAPrivateKey, content: str, signature: str) -> bool:
    try:
        key.public_key().verify(
            base64.b64decode(signature),
            content.encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except Exception:
        return False
    return True


@dataclass(frozen=True)
class KeySet:
    app_key: rsa.RSAPrivateKey
    alipay_key: rsa.RSAPrivateKey

    def env(self, **overrides: str) -> dict[str, str]:
        values = {
            "ALIPAY_APP_ID": TEST_APP_ID,
            "ALIPAY_PRIVATE_KEY": private_pem(self.app_key),
            "ALIPAY_PUBLIC_KEY": public_pem(self.alipay_key),
        }
        return {**values, **overrides}


def signed_notification(keys: KeySet, **fields: str) -> dict[str, str]:
    """一条由“支付宝”签名的异步通知表单。"""
    params = {
        "app_id": TEST_APP_ID,
        "charset": "utf-8",
        "notify_id": "notify-1",
        "notify_time": "2026-12-08 12:00:00",
        "notify_type": "trade_status_sync",
        "seller_id": TEST_SELLER_ID,
        "trade_no": "2026120822001400000000000001",
        "trade_status": "TRADE_SUCCESS",
        "total_amount": "1.00",
        "version": "1.0",
        **fields,
    }
    content = sign_content({k: v for k, v in params.items() if k != "sign_type"})
    return {**params, "sign_type": "RSA2", "sign": sign(keys.alipay_key, content)}


@dataclass
class FakeAlipayGateway:
    """按 method 返回预设业务节点并用支付宝私钥签名；同时校验商户请求签名。"""

    keys: KeySet
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw_bodies: dict[str, str] = field(default_factory=dict)
    status_code: int = 200
    calls: list[dict[str, str]] = field(default_factory=list)

    def post_form(self, url: str, params: Mapping[str, str]) -> GatewayResponse:
        request = dict(params)
        self.calls.append(request)
        if not verify(self.keys.app_key, sign_content(request), request.get("sign", "")):
            raise AssertionError("商户请求签名无效")
        method = request["method"]
        if method in self.raw_bodies:
            return GatewayResponse(self.status_code, self.raw_bodies[method])
        node = self.nodes.get(method)
        if node is None:
            raise AssertionError(f"假网关没有为 {method} 预设响应")
        return GatewayResponse(self.status_code, self.signed_body(method, node))

    def signed_body(self, method: str, node: dict[str, Any], *, error: bool = False) -> str:
        node_name = "error_response" if error else f"{method.replace('.', '_')}_response"
        raw = json.dumps(node, ensure_ascii=False, separators=(",", ":"))
        signature = sign(self.keys.alipay_key, raw)
        return f'{{"{node_name}":{raw},"sign":"{signature}"}}'

    def biz_content(self, index: int = -1) -> dict[str, Any]:
        return json.loads(self.calls[index]["biz_content"])


def trade_query_node(order_no: str, **fields: str) -> dict[str, str]:
    return {
        "code": "10000",
        "msg": "Success",
        "out_trade_no": order_no,
        "trade_no": "2026120822001400000000000002",
        "trade_status": "TRADE_SUCCESS",
        "total_amount": "1.00",
        "buyer_logon_id": "tes***@example.com",
        **fields,
    }


def trade_not_exist_node(order_no: str) -> dict[str, str]:
    return {
        "code": "40004",
        "msg": "Business Failed",
        "sub_code": "ACQ.TRADE_NOT_EXIST",
        "sub_msg": "交易不存在",
        "out_trade_no": order_no,
    }


def query_params_of(url: str) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
