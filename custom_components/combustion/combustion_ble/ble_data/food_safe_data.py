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

    POULTRY = 0
    MEATS = 1
    MEATS_GROUND = 2
    POULTRY_GROUND = 4
    SEAFOOD = 13
    SEAFOOD_GROUND = 14
    MILK = 15
    OTHER = 16
    SEAFOOD_STUFFED = 17
    EGGS = 18
    EGG_YOLK = 19
    EGG_WHITE = 20
    CREAMS = 21
    ICE_CREAM_MIX_OR_EGGNOG = 22
    CUSTOM = 0x3FF


@unique
class Serving(Enum):
    """Serving options for which safety calculations are available."""

    SERVED_IMMEDIATELY = 0
    COOKED_AND_CHILLED = 1


# Exact configuration bytes reported by probes after setup in the Combustion app.
_INTEGRATED_PRESETS = {
    # Poultry and ground meats: https://github.com/legrego/homeassistant-combustion/pull/122
    (IntegratedProduct.POULTRY, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "010084c40fc0129c6904"
    ),
    (IntegratedProduct.MEATS_GROUND, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "1100e8840ec012541404"
    ),
    (IntegratedProduct.MEATS, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "090040840ec012541404"
    ),
    (IntegratedProduct.POULTRY_GROUND, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "2100e8c40fc0129c6904"
    ),
    (IntegratedProduct.SEAFOOD, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "6900e8c410a01319c003"
    ),
    (IntegratedProduct.SEAFOOD_GROUND, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "7100e8c410a0132cc103"
    ),
    (IntegratedProduct.SEAFOOD_STUFFED, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "8900e8c412a013a4c603"
    ),
    (IntegratedProduct.EGGS, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "910084a40cf811dac903"
    ),
    (IntegratedProduct.EGG_WHITE, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "a1005824086011909c03"
    ),
    (IntegratedProduct.EGG_YOLK, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "9900a4c4119012f5e603"
    ),
    (IntegratedProduct.MILK, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "7900e8c40ab013102e03"
    ),
    (IntegratedProduct.CREAMS, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "a90020450b8014102e03"
    ),
    (IntegratedProduct.ICE_CREAM_MIX_OR_EGGNOG, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "b10056c5115815102e03"
    ),
    (IntegratedProduct.OTHER, Serving.SERVED_IMMEDIATELY): bytes.fromhex(
        "8100e8c412a013a4c603"
    ),
}


class FoodSafeData:
    LENGTH = 10
    OFF_CONFIGURATION = bytes(LENGTH)

    def __init__(
        self,
        food_safe_mode: FoodSafeMode,
        product: Product | int,
        serving: Serving,
        selected_threshold_reference_temperature: float,
        z_value: float,
        reference_temperature: float,
        d_value_at_rt: float,
        target_log_reduction: float,
        *,
        program_set: bool = True,
    ) -> None:
        self.food_safe_mode = food_safe_mode
        self.product = product
        self.serving = serving
        self.selected_threshold_reference_temperature = selected_threshold_reference_temperature
        self.z_value = z_value
        self.reference_temperature = reference_temperature
        self.d_value_at_rt = d_value_at_rt
        self.target_log_reduction = target_log_reduction
        self.program_set = program_set

    @staticmethod
    def encode_integrated_preset(product: IntegratedProduct, serving: Serving) -> bytes:
        """Return the captured configuration for this food and serving option."""
        if (payload := _INTEGRATED_PRESETS.get((product, serving))) is None:
            raise ValueError("No captured Safe Cook preset for this food and serving option")
        return payload

    @classmethod
    def from_raw(cls, data: bytes) -> "FoodSafeData | None":
        if len(data) != cls.LENGTH:
            return None
        settings = int.from_bytes(data, "little")
        try:
            mode = FoodSafeMode(settings & 0x7)
            serving = Serving((settings >> 13) & 0x7)
        except ValueError:
            return None
        product_type = SimplifiedProduct if mode is FoodSafeMode.SIMPLIFIED else IntegratedProduct
        product_code = (settings >> 3) & 0x3FF
        try:
            product = product_type(product_code)
        except ValueError:
            # Deprecated and unfamiliar product IDs still carry valid safety status.
            product = product_code
        return cls(
            food_safe_mode=mode,
            product=product,
            serving=serving,
            selected_threshold_reference_temperature=((settings >> 16) & 0x1FFF) / 20,
            z_value=((settings >> 29) & 0x1FFF) / 20,
            reference_temperature=((settings >> 42) & 0x1FFF) / 20,
            d_value_at_rt=((settings >> 55) & 0x1FFF) / 20,
            target_log_reduction=((settings >> 68) & 0xFF) / 10,
            program_set=data != cls.OFF_CONFIGURATION,
        )
