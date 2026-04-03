package orderdomain

import (
	"math"
	"testing"

	"trading-platform-api-go/models"
)

func TestValidateOrderCreate(t *testing.T) {
	ok := models.OrderCreate{
		Ticker: "A", UserID: "1", AccountID: "acc", Side: SideBuy,
		OrderType: TypeLimit, Quantity: 1, LimitPrice: 0,
	}
	if err := ValidateOrderCreate(ok); err != nil {
		t.Fatalf("valid create: %v", err)
	}
	if err := ValidateOrderCreate(models.OrderCreate{Ticker: "", UserID: "1", AccountID: "a", Side: SideBuy, OrderType: TypeLimit, Quantity: 1, LimitPrice: 1}); err == nil {
		t.Fatal("want error for empty ticker")
	}
}

func TestPatchTransitionMessage(t *testing.T) {
	const q = 100.0
	t.Run("pending partial ok", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPending, StatusPartiallyFilled, q, 0, 40); m != "" {
			t.Fatal(m)
		}
	})
	t.Run("pending partial equal qty", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPending, StatusPartiallyFilled, q, 0, 100); m == "" {
			t.Fatal("want error")
		}
	})
	t.Run("pending filled ok", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPending, StatusFilled, q, 0, 100); m != "" {
			t.Fatal(m)
		}
	})
	t.Run("partial repeat ok", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPartiallyFilled, StatusPartiallyFilled, q, 20, 50); m != "" {
			t.Fatal(m)
		}
	})
	t.Run("partial repeat same fill", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPartiallyFilled, StatusPartiallyFilled, q, 20, 20); m == "" {
			t.Fatal("want error")
		}
	})
	t.Run("filled from partial ok", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPartiallyFilled, StatusFilled, q, 50, 100); m != "" {
			t.Fatal(m)
		}
	})
	t.Run("invalid target", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPending, "CANCELLED", q, 0, 1); m == "" {
			t.Fatal("want error")
		}
	})
	t.Run("filled regression", func(t *testing.T) {
		if m := PatchTransitionMessage(StatusPartiallyFilled, StatusPartiallyFilled, q, 50, 40); m == "" {
			t.Fatal("want error")
		}
	})
	t.Run("float almost equal filled", func(t *testing.T) {
		qty := 0.3
		filled := 0.1 + 0.2 // 0.30000000000000004
		if m := PatchTransitionMessage(StatusPending, StatusFilled, qty, 0, filled); m != "" {
			t.Fatalf("want ok for float noise: %s", m)
		}
		if math.Abs(filled-qty) > OrderQtyEpsilon {
			t.Logf("note: |filled-qty|=%g", math.Abs(filled-qty))
		}
	})
}
