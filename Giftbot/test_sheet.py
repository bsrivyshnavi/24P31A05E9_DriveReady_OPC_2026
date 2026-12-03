
from tools import get_sheet

EXPECTED_HEADERS = [
    "Order ID",
    "Customer Name",
    "Occasion",
    "Items",
    "Box Customization",
    "Status",
    "Date"
]

try:

    sheet = get_sheet()

    print("Google Sheets connected successfully!")
    print("Worksheet:", sheet.title)

    actual_headers = sheet.row_values(1)

    print("\nActual headers:")
    print(actual_headers)

    print("\nExpected headers:")
    print(EXPECTED_HEADERS)

    if actual_headers != EXPECTED_HEADERS:

        print("\nERROR: Column headings do not match!")

        for index, expected in enumerate(EXPECTED_HEADERS):

            actual = (
                actual_headers[index]
                if index < len(actual_headers)
                else "Missing"
            )

            if actual != expected:

                print(
                    f"Column {index + 1}: "
                    f"Expected {expected!r}, "
                    f"Found {actual!r}"
                )

    else:

        print("\nColumn headings are correct!")

        # Test write access in a separate worksheet
        # without modifying existing order records

        test = sheet.spreadsheet.add_worksheet(
            title="Connection_Test",
            rows=5,
            cols=5
        )

        test.update_acell("A1", "GiftSphere Test")

        print("Google Sheets write test successful!")

        sheet.spreadsheet.del_worksheet(test)

        print("Temporary test worksheet removed.")
        print("\nALL TESTS PASSED!")

except Exception as error:

    print("\nGOOGLE SHEETS ERROR")
    print("Error type:", type(error).__name__)
    print("Error details:", str(error))
