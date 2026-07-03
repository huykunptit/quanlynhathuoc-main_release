from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from app import models, database
from app.routers.auth import get_admin_user
from app.routers.orders import OrderResponse
from datetime import datetime, timedelta, date
from typing import Optional

router = APIRouter(
    prefix="/admin",
    tags=["Admin"]
)

@router.get("/stats")
def get_dashboard_stats(db: Session = Depends(database.get_db), admin: models.User = Depends(get_admin_user)):
    """Trả về thống kê tổng quan cho dashboard"""
    total_revenue = db.query(func.sum(models.Order.total_amount)).scalar() or 0
    recent_orders = db.query(models.Order).order_by(models.Order.created_at.desc()).limit(10).all()
    total_questions = db.query(models.ChatHistory).count()

    status_rows = db.query(
        models.Order.status,
        func.count(models.Order.id)
    ).group_by(models.Order.status).all()

    status_breakdown = [
        {
            "status": status,
            "count": count,
        }
        for status, count in status_rows
    ]

    today = date.today()
    daily_revenue = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        day_start = datetime.combine(day, datetime.min.time())
        day_end = datetime.combine(day, datetime.max.time())
        revenue = db.query(func.sum(models.Order.total_amount)).filter(
            models.Order.created_at >= day_start,
            models.Order.created_at <= day_end,
        ).scalar() or 0
        daily_revenue.append({
            "date": day.isoformat(),
            "revenue": float(revenue),
        })
    
    # We use OrderResponse to format the recent_orders to make it easy for frontend
    formatted_recent_orders = []
    for order in recent_orders:
        items = []
        for item in order.items:
            items.append({
                "id": item.id,
                "product_id": item.product_id,
                "quantity": item.quantity,
                "price": item.price
            })
            
        formatted_recent_orders.append({
            "id": order.id,
            "total_amount": order.total_amount,
            "status": order.status,
            "shipping_address": order.shipping_address,
            "payment_method": order.payment_method,
            "note": order.note,
            "created_at": order.created_at.isoformat() if order.created_at else None,
            "items": items
        })

    return {
        "total_products": db.query(models.Product).count(),
        "total_orders": db.query(models.Order).count(),
        "total_users": db.query(models.User).count(),
        "total_revenue": total_revenue,
        "total_questions": total_questions,
        "pending_orders": db.query(models.Order).filter(models.Order.status == "pending").count(),
        "low_stock_products": db.query(models.Product).filter(models.Product.stock < 10).count(),
        "order_status_breakdown": status_breakdown,
        "daily_revenue": daily_revenue,
        "recent_orders": formatted_recent_orders
    }

@router.get("/users")
def get_all_users(
    search: Optional[str] = None,
    role: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(get_admin_user)
):
    query = db.query(models.User)

    if search:
        term = f"%{search}%"
        query = query.filter(
            models.User.email.ilike(term) |
            models.User.full_name.ilike(term) |
            models.User.phone.ilike(term)
        )

    if role == 'admin':
        query = query.filter(models.User.is_admin.is_(True))
    elif role == 'customer':
        query = query.filter(models.User.is_admin.is_(False))

    total = query.count()
    users = query.order_by(models.User.created_at.desc()).offset((page - 1) * limit).limit(limit).all()

    result = []
    for user in users:
        result.append({
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "phone": user.phone,
            "address": user.address,
            "is_active": user.is_active,
            "is_admin": user.is_admin,
            "created_at": user.created_at.isoformat() if user.created_at else None
        })

    return {
        "items": result,
        "total": total,
        "page": page,
        "page_size": limit,
    }


@router.get("/questions")
def get_questions(
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(database.get_db),
    admin: models.User = Depends(get_admin_user)
):
    query = db.query(models.ChatHistory).join(models.User, models.ChatHistory.user_id == models.User.id, isouter=True)

    if search:
        term = f"%{search}%"
        query = query.filter(
            models.ChatHistory.user_message.ilike(term) |
            models.ChatHistory.bot_response.ilike(term) |
            models.ChatHistory.session_id.ilike(term) |
            models.User.full_name.ilike(term) |
            models.User.email.ilike(term)
        )

    total = query.count()
    histories = query.order_by(models.ChatHistory.created_at.desc()).offset((page - 1) * limit).limit(limit).all()

    items = []
    for history in histories:
        items.append({
            "id": history.id,
            "session_id": history.session_id,
            "user_id": history.user_id,
            "user_name": history.user.full_name if history.user else 'Ẩn danh',
            "user_email": history.user.email if history.user else None,
            "user_message": history.user_message,
            "bot_response": history.bot_response,
            "confidence": history.confidence,
            "created_at": history.created_at.isoformat() if history.created_at else None,
        })

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": limit,
    }
