
from tools import get_sheet

sheet = get_sheet()

headers = [
    "Order ID",
    "Customer Name",
    "Occasion",
    "Items",
    "Box Customization",
    "Status",
    "Date"
]

sheet.update(
    range_name="A1:G1",
    values=[headers]
)

print("Google Sheet headings corrected successfully!")
print("Updated headers:", sheet.row_values(1))
