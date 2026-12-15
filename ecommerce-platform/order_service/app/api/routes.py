from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.api.dependencies import get_order_service
from app.api.schemas import (
    MarkShippedRequest,
    OrderItemResponse,
    OrderResponse,
    PlaceOrderRequest,
)
from app.api.security import Principal, current_principal, ensure_owner, require_admin
from app.domain.exceptions import DomainError
from app.domain.models import Order, ShippingAddress
from app.services.order_service import OrderService

router = APIRouter(prefix="/api/v1", tags=["Orders"])


def _to_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        status=order.status.value,
        items=[
            OrderItemResponse(
                product_id=i.product_id,
                name_snapshot=i.name_snapshot,
                price_snapshot=i.price_snapshot,
                quantity=i.quantity,
                line_total=i.line_total(),
            )
            for i in order.items
        ],
        total_amount=order.total(),
        currency=order.currency,
        payment_method=order.payment_method,
        tracking_number=order.tracking_number,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


@router.post("/users/{user_id}/orders", response_model=OrderResponse, status_code=201)
def place_order(
    user_id: str,
    req: PlaceOrderRequest,
    idempotency_key: str | None = Header(default=None, max_length=100),
    principal: Principal = Depends(current_principal),
    service: OrderService = Depends(get_order_service),
):
    ensure_owner(principal, user_id)
    address = ShippingAddress(**req.address.model_dump())
    try:
        order = service.place_order(user_id, address, req.payment_method, idempotency_key=idempotency_key)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    return _to_response(order)


def _owned_order(order_id: str, principal: Principal, service: OrderService) -> Order:
    try:
        order = service.get_order(order_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    ensure_owner(principal, order.user_id, allow_admin=True)
    return order


@router.get("/orders/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: str,
    principal: Principal = Depends(current_principal),
    service: OrderService = Depends(get_order_service),
):
    return _to_response(_owned_order(order_id, principal, service))


@router.get("/users/{user_id}/orders", response_model=list[OrderResponse])
def list_orders(
    user_id: str,
    limit: int = Query(50, le=100),
    offset: int = 0,
    principal: Principal = Depends(current_principal),
    service: OrderService = Depends(get_order_service),
):
    ensure_owner(principal, user_id, allow_admin=True)
    return [_to_response(o) for o in service.list_orders(user_id, limit, offset)]


@router.get("/orders/{order_id}/tracking")
def track_order(
    order_id: str,
    principal: Principal = Depends(current_principal),
    service: OrderService = Depends(get_order_service),
):
    order = _owned_order(order_id, principal, service)
    return {
        "order_id": order.id,
        "status": order.status.value,
        "tracking_number": order.tracking_number,
        "updated_at": order.updated_at,
    }


@router.post("/orders/{order_id}/processing", response_model=OrderResponse, dependencies=[Depends(require_admin)])
def start_processing(order_id: str, service: OrderService = Depends(get_order_service)):
    try:
        return _to_response(service.start_processing(order_id))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


@router.post("/orders/{order_id}/ship", response_model=OrderResponse, dependencies=[Depends(require_admin)])
def mark_shipped(order_id: str, req: MarkShippedRequest, service: OrderService = Depends(get_order_service)):
    try:
        return _to_response(service.mark_shipped(order_id, req.tracking_number))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


@router.post("/orders/{order_id}/deliver", response_model=OrderResponse, dependencies=[Depends(require_admin)])
def mark_delivered(order_id: str, service: OrderService = Depends(get_order_service)):
    try:
        return _to_response(service.mark_delivered(order_id))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: str,
    principal: Principal = Depends(current_principal),
    service: OrderService = Depends(get_order_service),
):
    # The state machine decides whether the order is still cancellable;
    # a shipped or finished order returns 409.
    _owned_order(order_id, principal, service)
    try:
        return _to_response(service.cancel_order(order_id))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
