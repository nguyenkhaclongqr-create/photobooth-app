import hashlib
import hmac
import os
import re
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import httpx

from .compositor import generate_qr_data_uri

_ORDER_CODE_RE = re.compile(r"\b((?:PB|PR|FR)[A-Z0-9]{4,12})\b", re.IGNORECASE)
_ORDER_CODE_LOOSE_RE = re.compile(r"((?:PB|PR|FR)[A-Z0-9]{6})", re.IGNORECASE)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def is_payos_configured() -> bool:
    return bool(_env("PAYOS_CLIENT_ID") and _env("PAYOS_API_KEY") and _env("PAYOS_CHECKSUM_KEY"))


def is_sepay_configured() -> bool:
    return bool(_env("SEPAY_API_KEY"))


def is_bank_vietqr_configured() -> bool:
    return bool(_env("BANK_ACCOUNT_NO"))


def extract_order_code(text: str) -> Optional[str]:
    if not text:
        return None
    upper_txt = str(text).upper()
    m = _ORDER_CODE_RE.search(upper_txt)
    if m:
        return m.group(1).upper()
    # Fallback for banks that strip spaces around transfer memo (e.g. FT24356PB8A2F9C)
    m2 = _ORDER_CODE_LOOSE_RE.search(upper_txt)
    return m2.group(1).upper() if m2 else None


def _compute_payos_signature(data: Dict[str, Any], checksum_key: str) -> str:
    """
    Compute PayOS HMAC-SHA256 signature over sorted key=value pairs joined by '&'.
    """
    parts = []
    for k in sorted(data.keys()):
        v = data[k]
        if v is None:
            v_str = ""
        elif isinstance(v, bool):
            v_str = "true" if v else "false"
        else:
            v_str = str(v)
        parts.append(f"{k}={v_str}")
    payload = "&".join(parts)
    return hmac.new(checksum_key.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def build_vietqr_payment_info(
    order_code: str,
    amount: int,
    base_url: str = "",
) -> Dict[str, Any]:
    """
    Build VietQR payment details using environment variables ONLY (never hardcoded).
    Priority:
      1. PayOS Create Payment Link API (when PAYOS_CLIENT_ID + PAYOS_API_KEY + PAYOS_CHECKSUM_KEY are set)
      2. Standard VietQR.io image URL (when BANK_ID + BANK_ACCOUNT_NO are set — works natively with SePay)
      3. Offline fallback QR encoding transfer info (for dev/preview when bank env vars aren't set yet)
    """
    bank_id = _env("BANK_ID", "BIDV") or "BIDV"
    account_no = _env("BANK_ACCOUNT_NO")
    account_name = _env("BANK_ACCOUNT_NAME")
    template = _env("VIETQR_TEMPLATE", "compact2") or "compact2"

    # 1. Try PayOS official payment-requests API if fully configured (and SePay is NOT primary)
    if is_payos_configured() and not is_sepay_configured():
        try:
            numeric_code = int(re.sub(r"\D", "", order_code) or "100001")
            return_url = f"{base_url}/?paid={order_code}" if base_url else "https://example.com"
            cancel_url = f"{base_url}/?cancel={order_code}" if base_url else "https://example.com"
            sign_fields = {
                "amount": int(amount),
                "cancelUrl": cancel_url,
                "description": order_code,
                "orderCode": numeric_code,
                "returnUrl": return_url,
            }
            sig = _compute_payos_signature(sign_fields, _env("PAYOS_CHECKSUM_KEY"))
            body = {**sign_fields, "signature": sig}
            resp = httpx.post(
                "https://api-merchant.payos.vn/v2/payment-requests",
                headers={
                    "x-client-id": _env("PAYOS_CLIENT_ID"),
                    "x-api-key": _env("PAYOS_API_KEY"),
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=10.0,
            )
            if resp.status_code == 200:
                j = resp.json()
                pdata = j.get("data") or {}
                raw_qr = pdata.get("qrCode")
                if raw_qr:
                    return {
                        "provider": "payos",
                        "bank_id": bank_id or str(pdata.get("bin") or ""),
                        "account_no": str(pdata.get("accountNumber") or account_no),
                        "account_name": str(pdata.get("accountName") or account_name),
                        "amount": int(amount),
                        "order_code": order_code,
                        "qr_image_url": generate_qr_data_uri(raw_qr),
                        "checkout_url": str(pdata.get("checkoutUrl") or ""),
                        "configured": True,
                    }
        except Exception:
            # Fall through gracefully to VietQR.io if PayOS call fails
            pass

    # 2. Standard VietQR.io (works seamlessly with SePay & Vietnamese banking apps)
    if bank_id and account_no:
        vietqr_url = (
            f"https://img.vietqr.io/image/{quote(bank_id)}-{quote(account_no)}-{quote(template)}.png"
            f"?amount={int(amount)}&addInfo={quote(order_code)}&accountName={quote(account_name)}"
        )
        return {
            "provider": "sepay" if is_sepay_configured() else "vietqr",
            "bank_id": bank_id,
            "account_no": account_no,
            "account_name": account_name,
            "amount": int(amount),
            "order_code": order_code,
            "qr_image_url": vietqr_url,
            "checkout_url": "",
            "configured": True,
        }

    # 3. Unconfigured fallback (dev preview without exposing real bank details)
    fallback_text = f"VIETQR|{order_code}|{int(amount)}VND"
    return {
        "provider": "unconfigured",
        "bank_id": "CHƯA CẤU HÌNH BANK_ID",
        "account_no": "CHƯA CẤU HÌNH BANK_ACCOUNT_NO",
        "account_name": "Cấu hình biến môi trường trên Render",
        "amount": int(amount),
        "order_code": order_code,
        "qr_image_url": generate_qr_data_uri(fallback_text),
        "checkout_url": "",
        "configured": False,
    }


def verify_and_parse_payment_webhook(
    headers: Dict[str, str],
    payload: Dict[str, Any],
) -> Tuple[str, str, int, str]:
    """
    Verify incoming webhook from PayOS (HMAC-SHA256 signature) OR SePay (Apikey header).
    Returns (provider, order_code, received_amount, tx_id).
    Raises ValueError (400/401) or RuntimeError (503) if unverified or invalid.
    """
    payos_key = _env("PAYOS_CHECKSUM_KEY")
    sepay_key = _env("SEPAY_API_KEY")

    if not payos_key and not sepay_key:
        raise RuntimeError("Webhook thanh toán chưa được cấu hình (thiếu PAYOS_CHECKSUM_KEY hoặc SEPAY_API_KEY).")

    lower_headers = {k.lower(): v for k, v in headers.items()}

    # --- Case A: PayOS Webhook ---
    if isinstance(payload.get("data"), dict) and "signature" in payload:
        if not payos_key:
            raise PermissionError("PAYOS_CHECKSUM_KEY chưa được cấu hình trên server.")
        data_obj = payload["data"]
        provided_sig = str(payload.get("signature") or "").strip().lower()
        expected_sig = _compute_payos_signature(data_obj, payos_key).lower()
        if not provided_sig or not hmac.compare_digest(provided_sig, expected_sig):
            raise PermissionError("Chữ ký HMAC PayOS không hợp lệ.")

        # PayOS sends code == "00" on success
        code_status = str(payload.get("code", "00"))
        if code_status not in ("00", "0", "200") and payload.get("success") is not True:
            raise ValueError("Giao dịch PayOS chưa thành công.")

        desc = str(data_obj.get("description") or "")
        order_code = extract_order_code(desc)
        if not order_code and data_obj.get("orderCode") is not None:
            order_code = f"PB{data_obj.get('orderCode')}"
        amount = int(data_obj.get("amount") or 0)
        tx_id = str(data_obj.get("reference") or data_obj.get("paymentLinkId") or "")
        if not order_code or amount <= 0:
            raise ValueError("Không trích xuất được mã đơn hàng hoặc số tiền từ PayOS.")
        return ("payos", order_code, amount, tx_id)

    # --- Case B: SePay Webhook ---
    auth_header = lower_headers.get("authorization", "").strip()
    x_api_key = lower_headers.get("x-api-key", "").strip()
    provided_sepay = ""
    if auth_header.lower().startswith("apikey "):
        provided_sepay = auth_header[7:].strip()
    elif auth_header.lower().startswith("bearer "):
        provided_sepay = auth_header[7:].strip()
    elif x_api_key:
        provided_sepay = x_api_key

    if sepay_key and provided_sepay:
        if not hmac.compare_digest(provided_sepay, sepay_key):
            raise PermissionError("SEPAY_API_KEY không hợp lệ.")

        transfer_type = str(payload.get("transferType") or "in").lower()
        if transfer_type != "in":
            raise ValueError("Bỏ qua giao dịch không phải tiền vào (transferType != 'in').")

        content_blob = " ".join(
            str(payload.get(k) or "") for k in ("code", "content", "description")
        )
        order_code = extract_order_code(content_blob)
        amount = int(payload.get("transferAmount") or payload.get("amount") or 0)
        tx_id = str(payload.get("referenceCode") or payload.get("id") or "")
        if not order_code or amount <= 0:
            raise ValueError("Không tìm thấy mã đơn hàng (PB.../PR.../FR...) hoặc số tiền hợp lệ trong giao dịch SePay.")
        return ("sepay", order_code, amount, tx_id)

    raise PermissionError("Thiếu hoặc sai chữ ký xác thực Webhook (PayOS HMAC / SePay Apikey).")


def verify_sepay_authorization(headers: Dict[str, str]) -> None:
    """
    Validate `Authorization: Apikey <SEPAY_API_KEY>` when SEPAY_API_KEY env var is configured.
    Raises PermissionError (401) on mismatch or missing header.
    """
    sepay_key = _env("SEPAY_API_KEY")
    if not sepay_key:
        return
    lower_headers = {k.lower(): v for k, v in headers.items()}
    auth_header = lower_headers.get("authorization", "").strip()
    x_api_key = lower_headers.get("x-api-key", "").strip()
    provided = ""
    if auth_header.lower().startswith("apikey "):
        provided = auth_header[7:].strip()
    elif auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()
    elif x_api_key:
        provided = x_api_key

    if not provided or not hmac.compare_digest(provided, sepay_key):
        raise PermissionError("Authorization Apikey SePay không hợp lệ.")
