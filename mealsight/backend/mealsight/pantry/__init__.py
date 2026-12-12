"""The Pantry Manager — plain Python tools over the local pantry table:
merging reported items, reading them back with freshness/expiry info,
removing consumed quantities, flagging what's about to go bad, and
building/reading grocery lists. All deterministic, no LLM calls
anywhere. No MCP wrapper yet — these are called directly for now.
"""

from mealsight.pantry.category import (
    EXPLICIT_CATEGORY_MAP,
    PANTRY_CATEGORIES,
    Category,
    resolve_category,
)
from mealsight.pantry.edit import PantryEditError, delete_items_by_id, edit_pantry_item
from mealsight.pantry.expiring import (
    flag_expiring,
    is_long_expired,
    split_usable_and_waste,
    usable_pantry_names,
)
from mealsight.pantry.grocery import (
    CATEGORY_TO_SECTION,
    SECTION_ORDER,
    STAPLE_ITEMS,
    create_grocery_list,
    get_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.models import (
    DeleteItemOutcome,
    DeleteItemsResult,
    EditItemResult,
    ExpiringItem,
    FlaggedPantryItem,
    FreshnessFilter,
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryQuantity,
    GrocerySection,
    MissingIngredientInput,
    MostWastedItem,
    PantryChangeDetail,
    PantryItem,
    PantryItemInput,
    PantryUpdateResult,
    RecipeMissingIngredients,
    RemovalDetail,
    RemovalItemInput,
    RemovalResult,
    WasteLogResult,
    WasteReason,
    WasteStats,
    WasteTimeRange,
    WasteTrend,
)
from mealsight.pantry.query import get_pantry
from mealsight.pantry.remove import remove_items
from mealsight.pantry.shelf_life import CATEGORY_DEFAULTS, ShelfLifeEntry, resolve_shelf_life
from mealsight.pantry.update import update_pantry
from mealsight.pantry.waste import WASTE_REASONS, InvalidWasteReasonError, get_waste_stats, log_waste

__all__ = [
    "PANTRY_CATEGORIES",
    "DeleteItemOutcome",
    "DeleteItemsResult",
    "EditItemResult",
    "PantryEditError",
    "delete_items_by_id",
    "edit_pantry_item",
    "CATEGORY_DEFAULTS",
    "CATEGORY_TO_SECTION",
    "EXPLICIT_CATEGORY_MAP",
    "SECTION_ORDER",
    "STAPLE_ITEMS",
    "WASTE_REASONS",
    "Category",
    "ExpiringItem",
    "FlaggedPantryItem",
    "FreshnessFilter",
    "GroceryList",
    "GroceryListItem",
    "GroceryListSection",
    "GroceryQuantity",
    "GrocerySection",
    "InvalidWasteReasonError",
    "MissingIngredientInput",
    "MostWastedItem",
    "PantryChangeDetail",
    "PantryItem",
    "PantryItemInput",
    "PantryUpdateResult",
    "RecipeMissingIngredients",
    "RemovalDetail",
    "RemovalItemInput",
    "RemovalResult",
    "ShelfLifeEntry",
    "WasteLogResult",
    "WasteReason",
    "WasteStats",
    "WasteTimeRange",
    "WasteTrend",
    "create_grocery_list",
    "flag_expiring",
    "split_usable_and_waste",
    "is_long_expired",
    "usable_pantry_names",
    "get_grocery_list",
    "get_pantry",
    "get_waste_stats",
    "log_waste",
    "remove_items",
    "resolve_category",
    "resolve_shelf_life",
    "set_grocery_item_checked",
    "update_pantry",
]
