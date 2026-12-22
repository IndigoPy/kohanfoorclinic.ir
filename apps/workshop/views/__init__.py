# apps/workshop/views/__init__.py

from .dashboard import workshop_dashboard
from .orders import workshop_order_list, workshop_order_detail
from .notes import update_workshop_notes
from .materials import update_item_materials

__all__ = [
    'workshop_dashboard',
    'workshop_order_list',
    'workshop_order_detail',
    'update_workshop_notes',
    'update_item_materials'
]