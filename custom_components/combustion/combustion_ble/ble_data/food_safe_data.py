"""Food Safe Data.

NOTE: This file does not have an upstream match
"""

from enum import Enum, unique


@unique
class FoodSafeMode(Enum):
    """Food Safe Mode."""

    SIMPLIFIED = 0x00
    INTEGRATED = 0x01


class Product(Enum):
    pass


@unique
class SimplifiedProduct(Product):
    """Selected product for food-safety using the simplified mode."""

    DEFAULT = 0x00
    ANY_POULTRY = 0x01
    BEEF_CUTS = 0x02
    PORK_CUTS = 0x03
    VEAL_CUTS = 0x04
    LAMB_CUTS = 0x05
    GROUND_MEATS = 0x06
    HAM_FRESH_SMOKED = 0x07
    HAM_COOKED = 0x08
    EGGS = 0x09
    FISH = 0xA
    LEFTOVERS = 0xB
    CASSEROLES = 0xC


@unique
class IntegratedProduct(Product):
    """Selected product for food-safety using the integrated mode."""

    DEFAULT = 0x00
    BEEF = 0x01
    BEEF_GROUND = 0x02
    CHICKEN = 0x03
    CHICKEN_GROUND = 0x04
    PORK = 0x05
    PORK_GROUND = 0x06
    HAM = 0x07
    HAM_GROUND = 0x08
    TURKEY = 0x09
    TURKEY_GROUND = 0xA
    LAMB = 0xB
    LAMB_GROUND = 0xC
    FISH = 0xD
    FISH_GROUND = 0xE
    DAIRY = 0xF
    CUSTOM = 0x3FF


@unique
class Serving(Enum):
    """Serving options for which safety calculations are available."""

    SERVED_IMMEDIATELY = 0
    COOKED_AND_CHILLED = 1


class FoodSafeData:
    LENGTH = 10

    def __init__(
        self,
        food_safe_mode: FoodSafeMode,
        product: Product,
        serving: Serving,
        selected_threshold_reference_temperature: float,
        z_value: float,
        reference_temperature: float,
        d_value_at_rt: float,
        target_log_reduction: float,
    ) -> None:
        self.food_safe_mode = food_safe_mode
        self.product = product
        self.serving = serving
        self.selected_threshold_reference_temperature = selected_threshold_reference_temperature
        self.z_value = z_value
        self.reference_temperature = reference_temperature
        self.d_value_at_rt = d_value_at_rt
        self.target_log_reduction = target_log_reduction

    @classmethod
    def encode_simplified(cls, product: SimplifiedProduct, serving: Serving) -> bytes:
        """Encode a Simplified program, whose calculation rules are set by firmware."""
        if not isinstance(product, SimplifiedProduct) or not isinstance(serving, Serving):
            raise ValueError("Choose a Simplified food category and serving option")
        settings = (serving.value << 13) | (product.value << 3)
        return settings.to_bytes(cls.LENGTH, "little")

    @classmethod
    def from_raw(cls, data: bytes) -> "FoodSafeData | None":
        if len(data) != cls.LENGTH:
            return None
        settings = int.from_bytes(data, "little")
        try:
            mode = FoodSafeMode(settings & 0x7)
            product_type = (
                SimplifiedProduct if mode is FoodSafeMode.SIMPLIFIED else IntegratedProduct
            )
            product = product_type((settings >> 3) & 0x3FF)
            serving = Serving((settings >> 13) & 0x7)
        except ValueError:
            return None
        return cls(
            food_safe_mode=mode,
            product=product,
            serving=serving,
            selected_threshold_reference_temperature=((settings >> 16) & 0x1FFF) / 20,
            z_value=((settings >> 29) & 0x1FFF) / 20,
            reference_temperature=((settings >> 42) & 0x1FFF) / 20,
            d_value_at_rt=((settings >> 55) & 0x1FFF) / 20,
            target_log_reduction=((settings >> 68) & 0xFF) / 10,
        )
