# GiftSphere AI

GiftSphere AI is a conversational gift shopping and bookkeeping prototype for a small retailer. Customers find gifts and place purchase requests through chat. The owner works in a separate local chat to review orders, verify simulated payments, manage stock and prepare accountant-ready Excel workbooks.

Small stores often track requests, stock and receipts in separate places. GiftSphere links those steps in SQLite so a completed sale automatically becomes an invoice, an inventory deduction and an accounting record. This reduces duplicate entry and gives the owner one place to find the figures behind a sale.

## What each chat can do

| Shopping chat | Private business chat |
| --- | --- |
| Search the catalogue and check stock | Review pending orders |
| Recommend gifts by occasion, budget, preference and quantity | Propose approvals, rejections and simulated payment verification |
| Build and edit a multi-item draft and review the bill | Complete verified sales and adjust stock |
| Confirm an order with delivery details | View inventory, low stock and best sellers |
| Track and cancel eligible orders from the current session | Query revenue, costs, gross profit and completed invoices |
| Download completed PDF invoices from the current session | Export bookkeeping workbooks |

The shopping chat opens directly. No registration or login is required. Its order access is tied to the live Streamlit shopping session. A new conversation in the same session keeps access to that session's earlier orders. A lost session, browser reconnection that starts a new session, or server restart can end customer access. Business records remain in SQLite and the owner can recover the invoice from their chat.

## Install on Windows

From the project directory in VS Code PowerShell, with Python 3.11 installed:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

If PowerShell blocks activation, run commands through `.\.venv\Scripts\python.exe` and use `-m streamlit` when launching Streamlit.

This workspace also has a tested Python 3.11 environment at `.venv311`. To use it directly, replace `python` in the commands below with `.\.venv311\Scripts\python.exe`.

Set `GROQ_API_KEY` and `GROQ_MODEL` in the root `.env` to enable Groq. The project uses `openai/gpt-oss-20b`, a model verified with a live tool call. Keep the key in `.env` and restart Streamlit after changing it. PowerShell environment variables take precedence over the corresponding values in `.env`. A Groq HTTP 404 usually means the configured model ID is unavailable to the account. The UI displays the latest connection issue in one place, and the terminal records the HTTP status and request ID when available. The local parser and shopping menu work if Groq is unavailable. [Groq tool-use support](https://console.groq.com/docs/tool-use/overview) · [Groq model catalogue](https://console.groq.com/docs/models)

Optional settings in `.env` include `BUSINESS_NAME`, `BUSINESS_ADDRESS`, `BUSINESS_CONTACT` and `LOW_STOCK_THRESHOLD`. Keep `APP_MODE=customer` in this shared file and set owner mode through the separate PowerShell process below.

## Run the two chats

Set `APP_MODE` before each launch. The PowerShell setting overrides the value in `.env`, and each process logs its selected mode when the first browser session opens. Restart the process to change its mode.

Start the customer chat in one PowerShell terminal.

```powershell
$env:APP_MODE = "customer"
python -m streamlit run app.py --server.port 8501 --server.address 127.0.0.1
```

Open a second terminal with the same virtual environment for the private owner chat.

```powershell
$env:APP_MODE = "owner"
python -m streamlit run app.py --server.port 8502 --server.address 127.0.0.1
```

Both processes use the same `data/giftsphere.db`. Startup creates the database and output directories as needed. An existing demo database gets a one-time catalogue upgrade that adds recipient tags, featured flags and new products while preserving existing prices, inventory and business records.

The private chat shows current order and low-stock counts alongside today's revenue, gross profit and tax in India Standard Time. Its quick actions open the approval and payment queues, show purchase and invoice records, and export daily, monthly or all-time Excel workbooks.

## Try a purchase

In the shopping chat on port 8501:

Use the quick actions for occasions, recipients, budgets, and order tracking. Product cards show prices before and after illustrative tax. To supply a photo for a demo product, place it in `data/images` with its product ID as the filename, for example `P002.webp`. The card shows a labelled placeholder when the folder has no matching image.

1. Say `I need a birthday gift under ₹1,000`.
2. Say `I want two personalized mugs and one wooden photo frame`. The bill shows INR 1,200 subtotal, INR 216 illustrative tax and INR 1,416 total.
3. Say `Checkout`, complete the local delivery form and select **Confirm order**. The chat returns the pending order number.
4. After the owner completes the order, say `Show my order status` or `Download invoice for order #1`. Use the order number shown at checkout.

In the private chat on port 8502:

1. Say `Show today's pending orders`.
2. Say `Approve order #1` with the returned reference, review the proposal and select **Confirm action**.
3. Say `Verify payment for order #1 by UPI` and confirm the simulated verification.
4. Say `Complete the sale` and confirm. The sale updates stock and makes the PDF available in both chats.
5. Say `What is today's gross profit?` and `Generate this month's accounting report`. For the example sale the owner sees INR 1,200 revenue, INR 700 cost of goods sold and INR 500 gross profit.
6. Say `Generate a report from 2026-12-01 to 2026-12-31` for custom dates or `Add 10 units to P002 stock` to propose an inventory adjustment.

## Workflow

```mermaid
flowchart LR
    Start([Chat turn]) --> Tool[Select an allowed tool]
    Tool --> Read[Catalogue, order status or accounting read]
    Tool --> Review[Quote or proposed owner action]
    Read --> Response([Chat response])
    Review --> Response
    Review --> Human{Human confirms}
    Human --> Pending[Pending order]
    Pending --> Approve[Owner approval]
    Approve --> Verify[Simulated verification]
    Verify --> Complete[Owner confirms completion]
    Complete --> SQL[Atomic invoice record, stock movement and sales record]
    SQL --> PDF[Generate PDF]
    SQL --> Excel[Excel export on request]
```

LangGraph uses conditional nodes and an in-memory checkpointer keyed by mode, shopping session and conversation. LangChain and ChatGroq select tool calls when configured. The app validates structured arguments with Pydantic and executes allowlisted operations locally. SQLite holds the durable order lifecycle. Invoice rendering follows the database commit and can be retried against its stored invoice record.

Item tax uses half-up rounding to the nearest paise. Revenue excludes tax and subtracts discounts. Gross profit is revenue minus historical item purchase costs. Reports use Asia/Kolkata dates and include completed sales in the financial figures. The payment sheet also shows pending and other order statuses for the selected period. Pandas and OpenPyXL build the seven-sheet workbook. ReportLab creates the PDF.

## Project files

| Path | Purpose |
| --- | --- |
| `app.py` | Streamlit chat and confirmation controls |
| `agents.py`, `graph.py`, `tools.py` | Tool selection, graph routing and business actions |
| `models.py`, `config.py` | Pydantic data contracts and startup settings |
| `database.py` | SQLite schema, seed catalogue and transactions |
| `invoice.py`, `accounting.py`, `reports.py` | Billing, accounting, PDF and Excel exports |
| `data/products.csv`, `data/giftsphere.db` | Demonstration catalogue and local database |
| `invoices/`, `reports/` | Generated PDFs and workbooks |
| `.env`, `.gitignore`, `requirements.txt` | Local configuration, Git exclusions and Python dependencies |
| `tests/` | Automated tests with temporary databases |

## Run tests

```powershell
python -m pytest -q
```

Tests exercise both chatbot layouts, the local parser and a mocked Groq tool call, order confirmation, session isolation, stock rollback, historical costs, duplicate prevention, PDF creation and numeric Excel output. They use temporary databases and fictional delivery details.

## Prototype limits

- Keep the owner process on a trusted local computer. The process rejects an owner startup address other than `127.0.0.1`. Keep its port private and give local filesystem access only to trusted operators.
- Payments are simulated. Product prices, stock and costs are demonstration data. Tax is illustrative. The PDF and workbook are prototype bookkeeping documents for accountant review.
- Groq receives chat prompts and recent user messages when configured. Enter names, phone numbers and addresses in the delivery form. The form fields and database results stay local.
- Stock is rechecked at completion. Pending orders leave stock available to other customers. Conversation memory lasts for the life of the process.
- Public deployment would require customer order recovery, owner authentication, a production data and retention policy, and validated payment and tax configuration. Future improvements include durable conversation recovery and verified payment integration.
