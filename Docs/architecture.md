# Technical architecture

AUris turns a set of offer documents into a versioned appraisal. The central design choice is to keep **what the document said**, **what the analyst accepted** and **what the reviewer approved** as separate records. A reviewer can trace a number from a draft back to the page that supports it.

## Runtime boundaries

```mermaid
flowchart TB
    UI["React workbench"]
    subgraph full["Private installation"]
        API["FastAPI"] --> GRAPH["LangGraph"]
        GRAPH --> DB[("SQL database")]
        GRAPH --> STORE[("Disk or S3")]
        API --> AUTH[("Sessions")]
    end
    subgraph demo["Public evaluation"]
        FN["Vercel API"] --> SEEDS["Synthetic cases"]
        FN --> SESS[("Turso")]
    end
    UI -->|Nginx or Vite| API
    UI -->|Guest| FN
    UI -.-> SNAP["Static snapshot"]
```

The private API owns ingestion, workflow execution, review and release. The browser sends requests to the same origin under `/api`. Compose runs PostgreSQL and persists files on a volume by default. The optional S3 profile runs SeaweedFS. Local development can use SQLite for both application data and a separate checkpoint file. Staff sessions use a separate SQLite store on the API host.

The public [evaluation API](../frontend/api/index.py) starts from [prepared synthetic cases](../backend/app/scenarios). Each guest writes to a private copy. The public function has no path to the private appraisal database. The [static snapshot](https://auris-red.vercel.app/dashboard?snapshot=1) works without interactive storage. See [access and deployment](workbench-access.md) for session limits and hosting configuration.

## Data flow

```mermaid
flowchart TD
    A["Registered files"] --> B["PDF text and OCR"]
    A --> C["Slide text"]
    B --> D["Cited candidates"]
    C --> D
    D --> E["Reconcile readings"]
    E --> F["Canonical facts"]
    E --> G["Exceptions"]
    F --> H["Decimal calculations"]
    H --> I["Policy checks"]
    F --> I
    G --> J["Review queue"]
    I --> J
    J -->|Correction| K["New fact and audit event"]
    K --> F
    J -.-> L["Draft reports"]
    J -->|Clear to submit| M["Maker and checker"]
    M -->|Current approval| N["Release bundle"]
    classDef audit fill:#fff2dc,stroke:#be5a15,color:#673706
    class G,J,K,M audit
```

| Stage | Implementation | Behaviour to check |
| --- | --- | --- |
| Register | [Ingestion](../backend/app/ingestion) and [storage](../backend/app/storage.py) | Hash the file, reject duplicates and record type, date, version, owner and confidentiality. A suggested document type needs confirmation. |
| Read | [Workers](../backend/app/extraction) and [schemas](contracts/schemas) | Preserve page numbers, printed labels, text, bounding boxes, reading method and confidence. Keep candidate values even when sources disagree. |
| Reconcile | [Field catalogue](../backend/app/extraction/FIELD_CATALOGUE.md) | Normalise units and apply source priority per field. Equal-priority conflicts need a person. A blank or unreadable amount stays unknown. A printed nil can support zero. |
| Calculate | [Calculation service](../backend/app/calculations/service.py) | Require eligible, cited facts. Persist exact decimal results, formula versions and blocking reasons. A [price scenario](financial-calculation-engine/api.md#preview-a-price) leaves stored results unchanged. |
| Check | [Policy workflow](../backend/app/review/policy.py) | Record the inputs, indicative comparison and unresolved terms for R01–R07. A person records a separate determination. |
| Review | [Review services](../backend/app/review) and [workbench](../frontend/src/workbench) | Show the cited region, retain reasons for corrections, invalidate dependent results and check the decision version on submission or approval. |
| Export | [Report builders](../backend/app/exports) | Produce cited XLSX, DOCX, PDF and ZIP downloads from stored records. Verify the sign-off chain again before serving a release. |

## What a correction changes

In the public analyst case, the entered ₹150 conflicts with the allocation letter. Adopting ₹105 creates a replacement fact with a reference to the previous row. The calculation uses **300,000 × ₹105 ÷ 10,000,000 = ₹3.15 crore**. A later change to any covered fact invalidates the prior sign-off.

The [workflow graph](../backend/app/workflow/graph.py) checkpoints each step under `run:<id>`. It fans out ingestion and extraction by document, aggregates the readings and records a manifest before calculation. If the review gate interrupts, the next resume rechecks corrections, recalculates and tests the gate again. It does not re-ingest the files. See [the review sequence](review-orchestration.md#workflow-and-checkpoints).

A draft may be downloaded during review. Release requires a completed run, a maker submission, an independent authorised checker and the release action for the same content. Pending or failed policy outcomes stay visible. The guest exercises stop before release.

## Evidence and verification

- An evidence ID depends on the file hash, page, box, method and text. The physical PDF page is one-based. The printed label is stored separately. Slide text has a slide number but no rendered page image.
- Only ingestion records feed text extraction. Regions created to support a selected fact cannot become input text on the next pass.
- [Metric snapshots](financial-calculation-engine/persistence-and-audit.md) retain exact decimal strings. The database’s numeric projection can be empty when the value does not fit.
- The application guards review events against edits and deletion. The [audit ZIP](contracts/data-contracts.md#draft-report-contract) includes field lineage, decisions and a checksum manifest. Retain the original files when recalculating a copy.

## How the readers handle disagreements

The [catalogue](../backend/app/extraction/catalog.py) defines which document types have priority for each field. [Reconciliation](../backend/app/extraction/reconcile.py) retains supporting and competing candidates. A selected fact links to its candidate. An equal-tier disagreement raises an exception. Each correction links to the row it supersedes.

- Monetary figures retain the printed value and unit alongside the exact normalised value in INR crore. A balance has an as-of date. A flow has a reporting period. The service checks entity, accounting basis and duration before comparing observations.
- The readers flag placeholders, low-confidence OCR, missing required fields, redactions, stale snapshots and failed arithmetic checks. Confidence below 0.90 triggers review. A document link alone cannot establish a dated market observation.
- Compare the [canonical facts endpoint](contracts/data-contracts.md#api-routes) with the field detail to see all the underlying readings. Starting a new extraction after recorded decisions requires a new run, preserving the review history.

## Deployment limits

Extraction runs inside the private API process. The staff session store assumes one host. Account management is manual. OCR quality depends on the source scan and the readers expect familiar document layouts. Redaction detection covers solid dark boxes. Neither detection nor a successful extraction establishes that a document is safe to publish.

See [local setup and optional providers](development.md) and [evaluation on a single development packet](evaluation-scorecard.md).
