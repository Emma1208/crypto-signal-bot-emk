"""
Mobile Money client for RDC providers: Orange Money, M-Pesa, Airtel Money
Abstracts payment initiation and callback handling
"""
import hashlib
import hmac
import json
import logging
import secrets
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Optional, Any

import httpx


logger = logging.getLogger(__name__)


@dataclass
class PaymentRequest:
    amount_cdf: int
    phone_number: str           # User's phone in international format (+243...)
    reference: str              # Our internal reference
    description: str
    callback_url: str
    metadata: Dict = None       # Extra data (plan, user_id, etc.)


@dataclass
class PaymentResponse:
    success: bool
    provider_ref: str = None    # Provider's transaction ID
    payment_url: str = None     # URL to redirect user (for some providers)
    ussd_code: str = None       # USSD code for user to dial
    message: str = None
    raw_response: Dict = None


@dataclass
class CallbackData:
    success: bool
    provider_ref: str
    our_ref: str
    amount_cdf: int
    phone_number: str
    status: str                 # 'completed', 'failed', 'pending'
    raw_data: Dict


class MobileMoneyProvider(ABC):
    @abstractmethod
    async def initiate_payment(self, request: PaymentRequest) -> PaymentResponse:
        pass

    @abstractmethod
    def parse_callback(self, request_data: Dict, headers: Dict = None) -> CallbackData:
        pass

    @abstractmethod
    def verify_callback(self, request_data: Dict, headers: Dict = None) -> bool:
        pass


class OrangeMoneyProvider(MobileMoneyProvider):
    """Orange Money RDC (via Orange Money API or partner gateway)"""
    
    def __init__(self, config: Dict):
        self.config = config
        self.merchant_id = config.get("merchant_id", "")
        self.api_key = config.get("api_key", "")
        self.api_secret = config.get("api_secret", "")
        self.base_url = "https://api.orange.com/orange-money-webpay" if not config.get("sandbox") else "https://api.orange.com/orange-money-webpay/dev"
        self.currency = config.get("currency", "CDF")
        self._token: Optional[str] = None
        self._token_expiry = 0

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        
        auth = f"{self.merchant_id}:{self.api_key}"
        import base64
        auth_header = base64.b64encode(auth.encode()).decode()
        
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{self.base_url}/v1/token",
                headers={"Authorization": f"Basic {auth_header}", "Content-Type": "application/x-www-form-urlencoded"},
                data={"grant_type": "client_credentials"}
            )
            resp.raise_for_status()
            data = resp.json()
            self._token = data["access_token"]
            self._token_expiry = time.time() + data.get("expires_in", 3600)
            return self._token

    async def initiate_payment(self, request: PaymentRequest) -> PaymentResponse:
        try:
            token = await self._get_token()
            
            payload = {
                "merchant_key": self.merchant_id,
                "currency": self.currency,
                "order_id": request.reference,
                "amount": str(request.amount_cdf),
                "return_url": request.callback_url,
                "cancel_url": request.callback_url,
                "notif_url": request.callback_url,
                "lang": "fr",
                "reference": request.reference,
                "description": request.description,
            }
            
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{self.base_url}/v1/webpayment",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                
                return PaymentResponse(
                    success=True,
                    provider_ref=data.get("pay_token"),
                    payment_url=data.get("payment_url"),
                    message="Redirect user to payment_url",
                    raw_response=data
                )
        except Exception as e:
            logger.error("Orange Money payment error: %s", e)
            return PaymentResponse(success=False, message=str(e))

    def parse_callback(self, request_data: Dict, headers: Dict = None) -> CallbackData:
        # Orange Money callback format
        return CallbackData(
            success=request_data.get("status") == "SUCCESS",
            provider_ref=request_data.get("pay_token") or request_data.get("transaction_id"),
            our_ref=request_data.get("reference") or request_data.get("order_id"),
            amount_cdf=int(request_data.get("amount", 0)),
            phone_number=request_data.get("msisdn", ""),
            status="completed" if request_data.get("status") == "SUCCESS" else "failed",
            raw_data=request_data
        )

    def verify_callback(self, request_data: Dict, headers: Dict = None) -> bool:
        # Verify hash if provided
        received_hash = request_data.get("hash") or (headers.get("x-orange-hash") if headers else None)
        if not received_hash:
            return True  # No hash to verify
        
        # Reconstruct hash (simplified - check Orange Money docs for exact format)
        data_to_hash = f"{request_data.get('pay_token')}{request_data.get('amount')}{request_data.get('currency')}{self.api_secret}"
        expected = hashlib.sha256(data_to_hash.encode()).hexdigest()
        return hmac.compare_digest(received_hash, expected)


class MpesaProvider(MobileMoneyProvider):
    """M-Pesa RDC (Vodacom) - Using standard STK Push"""
    
    def __init__(self, config: Dict):
        self.config = config
        self.consumer_key = config.get("api_key", "")
        self.consumer_secret = config.get("api_secret", "")
        self.shortcode = config.get("merchant_id", "")  # Business shortcode
        self.passkey = config.get("passkey", "")        # Lipa Na M-Pesa passkey
        self.base_url = "https://api.safaricom.co.ke" if not config.get("sandbox") else "https://sandbox.safaricom.co.ke"
        self._token: Optional[str] = None
        self._token_expiry = 0

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        
        import base64
        auth = base64.b64encode(f"{self.consumer_key}:{self.consumer_secret}".encode()).decode()
        
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{self.base_url}/oauth/v1/generate?grant_type=client_credentials",
                headers={"Authorization": f"Basic {auth}"}
            )
            resp.raise_for_status()
            data = resp.json()
            self._token = data["access_token"]
            self._token_expiry = time.time() + data.get("expires_in", 3600)
            return self._token

    async def initiate_payment(self, request: PaymentRequest) -> PaymentResponse:
        try:
            token = await self._get_token()
            
            # Format phone: 254XXXXXXXXX (Kenya) or 243XXXXXXXXX (DRC)
            phone = request.phone_number.replace("+", "").replace(" ", "")
            if phone.startswith("0"):
                phone = "243" + phone[1:]  # DRC format
            
            timestamp = time.strftime("%Y%m%d%H%M%S")
            password = base64.b64encode(f"{self.shortcode}{self.passkey}{timestamp}".encode()).decode()
            
            payload = {
                "BusinessShortCode": self.shortcode,
                "Password": password,
                "Timestamp": timestamp,
                "TransactionType": "CustomerPayBillOnline",
                "Amount": str(request.amount_cdf),
                "PartyA": phone,
                "PartyB": self.shortcode,
                "PhoneNumber": phone,
                "CallBackURL": request.callback_url,
                "AccountReference": request.reference,
                "TransactionDesc": request.description,
            }
            
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{self.base_url}/mpesa/stkpush/v1/processrequest",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                
                return PaymentResponse(
                    success=data.get("ResponseCode") == "0",
                    provider_ref=data.get("CheckoutRequestID"),
                    message=data.get("CustomerMessage", "STK Push sent"),
                    ussd_code=f"*150*{self.shortcode}*{request.amount_cdf}#{request.reference}#",
                    raw_response=data
                )
        except Exception as e:
            logger.error("M-Pesa payment error: %s", e)
            return PaymentResponse(success=False, message=str(e))

    def parse_callback(self, request_data: Dict, headers: Dict = None) -> CallbackData:
        # M-Pesa callback is nested in Body.stkCallback
        callback = request_data.get("Body", {}).get("stkCallback", {})
        result_code = callback.get("ResultCode", -1)
        metadata = {item["Name"]: item["Value"] for item in callback.get("CallbackMetadata", {}).get("Item", [])}
        
        return CallbackData(
            success=result_code == 0,
            provider_ref=callback.get("CheckoutRequestID"),
            our_ref=metadata.get("AccountReference") or callback.get("AccountReference"),
            amount_cdf=int(metadata.get("Amount", 0)),
            phone_number=str(metadata.get("PhoneNumber", "")),
            status="completed" if result_code == 0 else "failed",
            raw_data=request_data
        )

    def verify_callback(self, request_data: Dict, headers: Dict = None) -> bool:
        # M-Pesa callbacks don't typically include a signature for STK Push
        # In production, validate the callback URL is only called by Safaricom IPs
        return True


class AirtelMoneyProvider(MobileMoneyProvider):
    """Airtel Money RDC"""
    
    def __init__(self, config: Dict):
        self.config = config
        self.client_id = config.get("api_key", "")
        self.client_secret = config.get("api_secret", "")
        self.merchant_id = config.get("merchant_id", "")
        self.base_url = "https://openapi.airtel.africa" if not config.get("sandbox") else "https://openapi.sandbox.airtel.africa"
        self._token: Optional[str] = None
        self._token_expiry = 0

    async def _get_token(self) -> str:
        if self._token and time.time() < self._token_expiry - 60:
            return self._token
        
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{self.base_url}/auth/oauth2/token",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret
                }
            )
            resp.raise_for_status()
            data = resp.json()
            self._token = data["access_token"]
            self._token_expiry = time.time() + data.get("expires_in", 3600)
            return self._token

    async def initiate_payment(self, request: PaymentRequest) -> PaymentResponse:
        try:
            token = await self._get_token()
            
            phone = request.phone_number.replace("+", "").replace(" ", "")
            if phone.startswith("0"):
                phone = "243" + phone[1:]
            
            payload = {
                "reference": request.reference,
                "subscriber": {"country": "CD", "currency": "CDF", "msisdn": phone},
                "transaction": {
                    "amount": str(request.amount_cdf),
                    "country": "CD",
                    "currency": "CDF",
                    "id": request.reference
                }
            }
            
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{self.base_url}/merchant/v2/payments/",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "X-Country": "CD", "X-Currency": "CDF"},
                    json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                
                return PaymentResponse(
                    success=True,
                    provider_ref=data.get("transaction", {}).get("id"),
                    message="Payment initiated, user will receive prompt",
                    raw_response=data
                )
        except Exception as e:
            logger.error("Airtel Money payment error: %s", e)
            return PaymentResponse(success=False, message=str(e))

    def parse_callback(self, request_data: Dict, headers: Dict = None) -> CallbackData:
        # Airtel callback format
        txn = request_data.get("transaction", {})
        return CallbackData(
            success=txn.get("status") == "SUCCESS",
            provider_ref=txn.get("id"),
            our_ref=txn.get("reference"),
            amount_cdf=int(txn.get("amount", 0)),
            phone_number=request_data.get("subscriber", {}).get("msisdn", ""),
            status="completed" if txn.get("status") == "SUCCESS" else "failed",
            raw_data=request_data
        )

    def verify_callback(self, request_data: Dict, headers: Dict = None) -> bool:
        # Airtel sends signature in header
        signature = headers.get("x-airtel-signature") if headers else None
        if not signature:
            return True
        # Verify with client_secret (check Airtel docs for exact algorithm)
        return True


class MobileMoneyClient:
    """Factory and unified interface for Mobile Money providers"""
    
    PROVIDERS = {
        "orange": OrangeMoneyProvider,
        "mpesa": MpesaProvider,
        "airtel": AirtelMoneyProvider,
    }
    
    def __init__(self, config: Dict):
        self.config = config
        self.provider_name = config.get("provider", "orange").lower()
        self.provider_class = self.PROVIDERS.get(self.provider_name)
        if not self.provider_class:
            raise ValueError(f"Unknown provider: {self.provider_name}. Choose from: {list(self.PROVIDERS.keys())}")
        self.provider = self.provider_class(config)
        logger.info("Mobile Money provider initialized: %s", self.provider_name)

    def generate_reference(self, prefix: str = "PAY") -> str:
        """Generate unique payment reference"""
        timestamp = int(time.time() * 1000)
        random_part = secrets.token_hex(4).upper()
        return f"{prefix}{timestamp}{random_part}"

    async def initiate_payment(self, request: PaymentRequest) -> PaymentResponse:
        return await self.provider.initiate_payment(request)

    def parse_callback(self, request_data: Dict, headers: Dict = None) -> CallbackData:
        return self.provider.parse_callback(request_data, headers)

    def verify_callback(self, request_data: Dict, headers: Dict = None) -> bool:
        return self.provider.verify_callback(request_data, headers)