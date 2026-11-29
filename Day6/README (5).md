# Clothing Store AI Chatbot using LangGraph

## Overview

An AI-powered clothing store chatbot that uses Groq and LangGraph to classify customer messages, route them to the appropriate node, answer product questions and collect order details. Conversation memory allows the chatbot to retain information across messages.

## Objectives

- Design a workflow with decision-based routing.
- Define shared state using TypedDict.
- Classify customer intent using Pydantic and Literal.
- Build nodes and conditional edges using LangGraph.
- Visualize the workflow and test every branch using streaming.

## Technologies Used

- Python
- Google Colab
- Groq API (openai/gpt-oss-120b)
- LangChain
- LangGraph
- Pydantic

## Workflow

```mermaid
flowchart TD
    A([START]) --> B[Classify intent]
    B --> C{Customer intent?}
    C -->|faq| D[FAQ node]
    C -->|order| E[Order node]
    C -->|other| F[Other node]
    D --> G([END])
    E --> G
    F --> G
```

## Task Implementation

| Task | Implementation |
| --- | --- |
| Draw the workflow | Design a flowchart with a decision diamond. |
| Define state | Use ClothingState with messages, intent and reply. |
| Build the router | Classify order, faq and other intents and route through four nodes using conditional edges. |
| Visualize the graph | Generate the graph in Colab using draw_mermaid_png() and compare it with the paper drawing. |
| Test every path | Use app.stream() with stream_mode="updates" to inspect node outputs and save them in the notebook. |

## Sample Test Cases

| Customer message | Expected intent | Expected behaviour |
| --- | --- | --- |
| What is the price of jeans? | faq | Returns Rs 1299. |
| I want two black T-shirts. | order | Asks for missing order details. |
| Hello | other | Returns a welcome message. |

## Conversation Memory

The enhanced workflow uses add_messages, InMemorySaver and a unique thread ID to retain previous messages within a conversation. Customers do not need to repeat previously provided order details. Memory is temporary and is lost when the Colab runtime restarts.

## How to Run

1. Open the notebook in Google Colab.
2. Install the required Python libraries.
3. Add your Groq API key to Colab Secrets and enable notebook access.
4. Run the model, state, classifier, node and graph initialization cells in order.
5. Visualize the graph and test all three branches.
6. For the memory-enabled graph, pass messages and a consistent thread ID configuration to app.stream() or app.invoke().
7. Save the notebook with the streamed outputs.

## Learning Outcomes

- Understanding nodes, edges, state and graph compilation.
- Implementing intent classification and conditional routing.
- Inspecting graph execution through streaming.
- Maintaining multi-turn conversation history.

## Limitations

Product prices are sample values. The chatbot collects order details but does not persist confirmed orders to Google Sheets. The test cases above describe expected behaviour; actual streamed results and the paper-diagram comparison must be verified in Colab.
