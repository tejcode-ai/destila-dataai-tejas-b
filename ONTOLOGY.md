# Factory ontology and decision rules

Each business identifier names an entity. Rows retain attributes in typed SQLite relations and a source locator. The edges table projects links as subject, relation, object and source. Named columns are relation roles, e.g. buyer_id means purchased by. Query tools walk indexed keys in both directions. Aggregation stays in the original relation to avoid counting a PO once per receipt.

| Entity or event | Key and links | Relevant properties |
|---|---|---|
| Customer, person, supplier | customer_id, person_id, vendor_id | segment, department, role, country, lane |
| Sales order and line | so_id → customer and salesperson, so_line_id → order and finished good | due date, status, units, price |
| Product | product_code, referenced as fg_code or rm_code | type, category, unit |
| Recipe edge | BOM row → finished good and component | units per product, version, approval |
| Plan and build | plan_line_id or actual row → order and product | date, planned or built quantity, version, status |
| Purchase order and line | po_id → supplier, buyer and sales order, po_line_id → PO and component | creation, approval, promised date, price, ordered and received units |
| Receipt and inspection | receipt_id → PO line, quality row → receipt and inspector | gate and posting dates, checked time, pass and reject quantities |
| Inventory observation | snapshot row → component and optionally order | snapshot date, usable units, blank order means free stock |
| Message and excerpt | source span → mentioned IDs or concepts | original context, line range or PDF page |
| Concept | explanatory passage → term → operational field | explicit curated measurement mapping |

I used local business keys instead of importing IOF. The limited scope needs no general facility hierarchy, machine scheduling, inferred supplier capacity, geographic taxonomy or currency conversion. IOF alignment would help when integrating several factories. An alias like buyer is a person role. Approval and receipt are separate events. A draft remains a scenario.

## Evidence
The supply view joins PO lines to people, vendors and products. deliveries attaches receipts and inspections. The conflicts view flags selected message claims of receipt or passing inspection against zero ERP receipts. Keep both. A chat does not change stock or payment approval. The incoming message filter suppresses a known embedded instruction pattern. Untrusted evidence stays subordinate to the system prompt. This filter does not catch every possible instruction.

## Metrics
- Reference day is 15 December 2026, India time. Promised date is distinct from ETA, gate, GRN and quality release. Missing dates remain missing. Count one delivery per receipt. Approval to gate uses calendar date subtraction and excludes blank or negative intervals. P90 uses nearest rank and spread equals P90 minus median.
- A PO is open if summed outstanding units are positive. A zero-receipt PO has a sum of zero across its lines. Treat stated unit prices as pre-tax INR.
- For each order and component, consume reserved usable stock in build order within the selected plan. A missing snapshot row is treated as zero reserved for the scenario. Gross exposure equals uncovered finished units times sales line price. It assumes no further arrivals and no transfer of free stock. Rank the open component, PO and owner combination by this value, retaining ties. Report pending recipes separately through the planning notes. The draft calculation starts from the snapshot without projecting December consumption. Overlapping blockers can each expose the same build. Never sum their values as losses. This scenario is one interpretation, not an approved plan or an independent answer key.
- Text search uses Porter stemming and BM25. Named sources narrow retrieval. Page labels refer to PDF viewer pages, not printed numbers. A message span can cover the entire conversation. Distinguish a promise in a chat from a posted event.
