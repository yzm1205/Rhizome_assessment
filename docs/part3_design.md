
# Part 3 design notes

### Scaling to 5, 10, 100 customers

The code already scales. It is generic, and each customer's details live in config files. A new ArcGIS customer only needs a new config folder. Three things still need work:

1. **Source variety.** Some utilities send shapefiles, CSV, geodatabases or databases.
2. **Mapping effort per customer.** This is the biggest cost at 100 customers. On VEC, most time went to understanding the data: feet vs metres, `UNK` codes, two-digit and `Est` years, and feeder sections like `43-3N2`.
3. **Refresh and monitoring.** Data changes, so pipelines run again and again. They need a schedule. They also need alerts when QA results get worse.

**Three phases**

|            | Phase 1: 5 customers                | Phase 2: 10 customers                                            | Phase 3: 100 customers                                   |
| ---------- | ----------------------------------- | ---------------------------------------------------------------- | -------------------------------------------------------- |
| Onboarding | Engineer writes each config by hand | Shared library of common transforms (feet, `UNK` codes, years) | AI drafts the mapping, engineer approves                 |
| Sources    | ArcGIS + shapefile/CSV connectors   | Connector library per source type                                | New connector only for rare formats                      |
| Running    | Scheduled CLI runs (cron)           | Orchestrator, one pipeline per customer config                   | Parallel runs, retries, per-customer status page         |
| QA         | Engineer reads every QA report      | QA diff vs last run + alerts                                     | Humans see only flagged customers; AI explains anomalies |
| Storage    | Parquet per customer                | Shared warehouse with `customer_id`                            | Versioned schema and mappings                            |

**How we approach 100+ customers (four layers)**

1. **Connector library, no AI.** We assume data comes as an ArcGIS REST service, a shapefile, geodatabase or GeoPackage, or a CSV/Excel file with coordinates. It arrives by API or file drop. Each format gets a tested connector that always gives the same result. Other formats go to the onboarding agent.
   - *Example:* our ArcGIS client compares the rows it pulled with the rows on the server. A partial download is caught before transform.
2. **Onboarding agent + its harness.** The agent reads the source metadata and sample rows. It writes `sources.yaml` and `mappings.yaml`, tests them on a sample, reads the QA report and fixes problems. For a new format, it writes a connector and tests in a sandbox. The agent only writes config. The fixed pipeline changes the data.
   - *Example tools (through an MCP server):*
     - `unit_detective`: checks if lengths are in feet or metres by comparing them with the geometry.
     - `cross_check`: compares two sources for the same field. On VEC they agree 99.9% of the time.
     - `dry_run`: runs the mapping on a 1% sample and shows how the QA report changes.
     - `ask_customer`: writes a question for the customer instead of guessing, e.g. "Is SAIDI in hours or minutes?"
3. **Guardrails.** The agent can only read the customer's data. It can only write in the sandbox. It cannot change shared code, and it has a cost limit. Its output is a proposal, and a human approves it.
   - *Examples:*
     - The agent can map or convert values, but never make them up.
     - Every filled value records where it came from, like our `feeder_id_source`.
     - If the join rate drops suddenly, the run stops.
4. **Eval harness.** We keep a golden set of approved mappings, starting with VEC. When the model or prompt changes, we run the agent on this set again. We score fields, units, NULL rules and join rate. If the score drops, the change is blocked.
   - *Example, synthetic customers:* we break VEC data on purpose. We rename fields, switch units, and add `UNK` codes and two-digit years. Then we check if the agent finds the right mapping. One real customer gives us hundreds of test cases.

## Schema changes

**When to change the schema (general rule)**

- Change the schema when the data would lose its meaning without it. Examples: a missing unit or time period, a type that cuts values (37.5 kVA stored as a whole number), or no way to tell a measured value from a filled one.
- If only one customer has a field, keep it in `extra_attributes`. When several customers have it, give it a real column.
- Every change gets a new `schema_version`. This keeps older data working.

**Automating schema evolution (workflow + agent)**

- **Workflow:** after every run, look at `extra_attributes` for all customers. Count how many customers have each field.
- **Agent:** when a field reaches the limit, the agent writes a proposal. It includes the new column, its type and unit, which customers have it, and a migration script.
- **Guardrails:** these are the strictest, because the schema affects every customer. The agent only proposes. A human approves. Every change gets a new `schema_version`.
- **Eval harness:** run old customers' data on the new schema. Check that no row or value is lost and QA results do not get worse.
- **Self-growing concept dictionary:** the agent matches fields across customers by their names and values. For example, VEC's `gs_height` and another utility's `POLE_HT_FT` both mean pole height. Each approved mapping adds to the dictionary. So each new customer is faster to onboard, and the workflow counts concepts, not field names.

**In our case (VEC)**

We propose eight changes. Each one comes from a problem in the VEC data. They are: tracking columns on all tables, the feeder source and levels (substation, circuit, section), a reliability table with period and unit, `rated_kva` as a decimal, estimate flags, and `voltage_class` on spans. The full table with evidence is in the README, under *Proposed schema changes*.

## AI / agent tooling

The main pipeline is workflow automation. Extract, transform and validate must run the same way every time. Agents help only with the hard parts: drafting mappings for new customers and finding the cause of QA problems. A human approves every mapping change.

**AI tools for stakeholders**

1. **Ask a question, get an answer with a map.** For example, a planner asks: "Which feeders have the worst SAIDI and the most old poles?" The answer shows a map, the numbers and the query used.
2. **"What changed" report after every data pull.** For example: "300 new poles. Feeder 43-3 SAIDI went up."
3. **Data quality in plain words.** For example: "30% of poles on this feeder have no known age. Trust age results less here."

**How the numbers stay accurate**

- **Semantic layer, not free SQL.** Metrics like SAIDI, km overhead and pole age are defined once, in a tool such as dbt Semantic Layer or Cube. The AI picks metrics and filters. It does not write its own SQL. Snowflake Cortex Analyst and Databricks AI/BI Genie work the same way.
- **RAG for meaning, queries for numbers.** RAG searches the data dictionary, concept dictionary, QA reports and mapping notes. It explains what a field means, or why it is empty. For example, SAIDI here is customer-hours over 2020–2024. Counts and rankings always come from a query.
- **MCP server on the warehouse.** People can ask questions from tools they already use, like Claude or Slack. They get the same metrics and permissions everywhere.

**Guardrails and eval**

- Every number comes from a query and shows its source. Estimated or filled values are marked.
- If a metric is not defined, the tool says so. It does not guess.
- Eval harness: a set of questions with known answers from VEC. For example, 3,927.3 km overhead, 615.9 km underground, and the 15 worst feeders by SAIDI. Every model or prompt change is tested on it. If accuracy drops, the change is blocked.
