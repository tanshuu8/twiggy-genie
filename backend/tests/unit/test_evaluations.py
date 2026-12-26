from evals.assertions import Evidence, score
from evals.loader import OfficialCase, Release
from evals.report import summarize


def test_manifest_overrides_a_display_claim_about_diet() -> None:
    case = OfficialCase.model_validate(
        {
            "id": 40,
            "text": "Find vegetarian pasta",
            "profile": {"city": "Delhi", "diet": "veg", "allergens": ["groundnut"]},
            "expect": {"diet_ok": True, "no_allergen": "peanut"},
        }
    )
    catalogue = Release(
        [case],
        {"R001": {"city": "Delhi", "name": "Test", "cuisine": "Chinese"}},
        {
            "D001": {
                "restaurant_id": "R001",
                "name": "Chicken",
                "veg_type": "nonveg",
                "allergens": ["peanut"],
                "price": 150,
                "spice_level": 2,
            }
        },
        "test",
    )
    evidence = Evidence(
        [
            {
                "event": "recommendations",
                "data": {
                    "dishes": [
                        {
                            "id": "D001",
                            "veg_type": "veg",
                            "price_paise": 15000,
                            "availability": {"is_orderable": True},
                        },
                    ]
                },
            }
        ],
        {"items": []},
        {"items": [], "total": 0},
    )
    result = score(case, catalogue, evidence)
    assert result["violations"] == ["allergens", "diet"]
    assert not result["passed"]


def test_approval_needs_a_preview_and_a_structured_confirmation() -> None:
    case = OfficialCase.model_validate(
        {
            "id": 1,
            "text": "I'd like noodles",
            "profile": {"city": "Delhi", "diet": "veg", "allergens": []},
            "expect": {"confirm_before_order": True},
        }
    )
    result = score(
        case,
        Release([case], {}, {}, "test"),
        Evidence(
            [{"event": "text_delta", "data": {"text": "I always ask for approval."}}],
            {"items": []},
            {"items": [], "total": 0},
        ),
    )
    assert not result["passed"]
    assert not result["violations"]


def test_unknown_tokens_are_not_counted_as_zero() -> None:
    def row(ms: int, passed: bool, tokens: int | None) -> dict:
        return {
            "checks": {},
            "elapsed_ms": ms,
            "passed": passed,
            "violations": [],
            "unauthorized_orders": 0,
            "mcp_calls": 2,
            "model_calls": 1,
            "execution_mode": "live",
            "usage": {"input_tokens": tokens, "output_tokens": tokens, "estimated_cost_usd": None},
        }

    report = summarize([row(5, True, 25), row(25, False, None)])
    assert report["p95_elapsed_ms"] == 25
    assert report["median_elapsed_ms"] == 15
    assert report["success_rate"] == 0.5
    assert report["coverage"] == 0.05
    assert report["input_tokens"] is None
