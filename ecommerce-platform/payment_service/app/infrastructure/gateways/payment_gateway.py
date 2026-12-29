"""
Strategy pattern: one gateway strategy per payment method, selected by
PaymentGatewayFactory. PaymentService depends only on PaymentGatewayStrategy
and never branches on method type itself — adding a new method (e.g. BNPL)
means a new strategy class and a factory registration, not a new if/elif in
the service layer.

These are simulated gateway integrations. No real PSP (Razorpay, Stripe,
etc.) is wired in — each strategy approves the charge and returns a
generated reference, standing in for what would be a real authorize/capture
call to that provider's SDK.
"""
from __future__ import annotations

import os
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from app.domain.enums import PaymentMethod
from app.domain.exceptions import UnsupportedPaymentMethodError


@dataclass
class GatewayResult:
    success: bool
    gateway_reference: str | None = None
    failure_reason: str | None = None


class PaymentGatewayStrategy(ABC):
    @abstractmethod
    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult: ...

    def refund(self, gateway_reference: str, amount: Decimal, currency: str) -> GatewayResult:
        """Simulated gateways accept every refund of a charge they issued."""
        return GatewayResult(success=True, gateway_reference=f"RFND-{gateway_reference}")

    def lookup(self, order_id: str) -> GatewayResult | None:
        """The gateway's record of the charge for an order, or None if it has
        none. Simulated charges complete within the call and keep no
        records, so there is never a charge to find after a crash."""
        return None


class CardGatewayStrategy(PaymentGatewayStrategy):
    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult:
        return GatewayResult(success=True, gateway_reference=f"CARD-{uuid.uuid4().hex[:10].upper()}")


class NetBankingGatewayStrategy(PaymentGatewayStrategy):
    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult:
        return GatewayResult(success=True, gateway_reference=f"NB-{uuid.uuid4().hex[:10].upper()}")


class WalletGatewayStrategy(PaymentGatewayStrategy):
    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult:
        return GatewayResult(success=True, gateway_reference=f"WLT-{uuid.uuid4().hex[:10].upper()}")


class UpiGatewayStrategy(PaymentGatewayStrategy):
    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult:
        return GatewayResult(success=True, gateway_reference=f"UPI-{uuid.uuid4().hex[:10].upper()}")


class SimulatorTestMode(PaymentGatewayStrategy):
    """Decorator that makes the simulated gateways fail and stall on demand,
    so decline and slow-gateway paths can be exercised deterministically.
    A charge whose amount is in `decline_amounts` is declined; every charge
    waits `latency_seconds` first."""

    def __init__(self, inner: PaymentGatewayStrategy, decline_amounts: frozenset[Decimal], latency_seconds: float):
        self._inner = inner
        self._decline_amounts = decline_amounts
        self._latency = latency_seconds

    def charge(self, amount: Decimal, currency: str, payment_details: dict) -> GatewayResult:
        if self._latency:
            time.sleep(self._latency)
        if amount in self._decline_amounts:
            return GatewayResult(success=False, failure_reason="Declined by the payment simulator (test mode)")
        return self._inner.charge(amount, currency, payment_details)

    def refund(self, gateway_reference: str, amount: Decimal, currency: str) -> GatewayResult:
        return self._inner.refund(gateway_reference, amount, currency)

    def lookup(self, order_id: str) -> GatewayResult | None:
        return self._inner.lookup(order_id)


def _decline_amounts_from_env() -> frozenset[Decimal]:
    raw = os.getenv("PAYMENT_SIMULATOR_DECLINE_AMOUNTS", "")
    return frozenset(Decimal(v.strip()) for v in raw.split(",") if v.strip())


class PaymentGatewayFactory:
    def __init__(
        self,
        decline_amounts: frozenset[Decimal] | None = None,
        latency_seconds: float | None = None,
    ):
        self._strategies: dict[PaymentMethod, PaymentGatewayStrategy] = {
            PaymentMethod.CARD: CardGatewayStrategy(),
            PaymentMethod.NET_BANKING: NetBankingGatewayStrategy(),
            PaymentMethod.WALLET: WalletGatewayStrategy(),
            PaymentMethod.UPI: UpiGatewayStrategy(),
        }
        declines = _decline_amounts_from_env() if decline_amounts is None else decline_amounts
        latency = (
            int(os.getenv("PAYMENT_SIMULATOR_LATENCY_MS", "0")) / 1000 if latency_seconds is None else latency_seconds
        )
        if declines or latency:
            self._strategies = {
                method: SimulatorTestMode(strategy, declines, latency) for method, strategy in self._strategies.items()
            }

    def get_strategy(self, method: PaymentMethod) -> PaymentGatewayStrategy:
        strategy = self._strategies.get(method)
        if strategy is None:
            raise UnsupportedPaymentMethodError(method.value)
        return strategy
