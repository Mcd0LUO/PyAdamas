# Decimal.to_integral_value bypasses quantize when the exponent is non-negative.
import decimal

d = decimal.Decimal("1" * 30)
print("dec", d.to_integral_value())
print("dec2", decimal.Decimal("1.25").to_integral_value())
print("dec3", decimal.Decimal("1.25").to_integral_value("ROUND_UP"))

# --- expect ---
# dec 111111111111111111111111111111
# dec2 1
# dec3 2
