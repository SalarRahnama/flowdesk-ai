from datetime import UTC, datetime
from uuid import uuid4

from flowdesk.support_models import OrderDetail


def test_order_detail_serializes_parent_and_item_amounts_as_exact_decimal_strings():
    amount = 9_007_199_254_740_993
    detail = OrderDetail.model_validate(
        {
            "id": uuid4(),
            "customer_id": uuid4(),
            "order_number": "SIM-1001",
            "currency": "USD",
            "currency_exponent": 2,
            "total_minor": amount,
            "status": "processing",
            "created_at": datetime.now(UTC),
            "items": [
                {
                    "id": uuid4(),
                    "line_number": 1,
                    "sku": "DEMO",
                    "description": "Synthetic",
                    "quantity": 1,
                    "unit_minor": 10_000_000_000,
                }
            ],
            "fulfillments": [],
            "items_truncated": False,
            "fulfillments_truncated": False,
        }
    ).model_dump(mode="json")
    assert detail["total_minor"] == str(amount)
    assert detail["items"][0]["unit_minor"] == "10000000000"
