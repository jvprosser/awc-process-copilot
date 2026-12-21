# Pack Studio Copilot

Pack Studio is the place where a business owner changes how a case is decided, then sees the effect before anything is published. It does not handle live claims, submissions, or distribution requests. Those stay with the operational copilots.

A pack is the rulebook for one kind of case. Claims, first notice of loss, voice first notice, underwriting, retirement distributions, and rollovers each have a pack. The pack says which facts matter, which questions the router asks, and which person or queue receives the case.

## What a business user can change

Typical changes are a threshold, a required document check, a checkpoint question, a message template, or a field the router is allowed to read. The studio explains the current rule in ordinary language. Raw rule text is shown only when the user asks for it.

The studio works on a scratch copy. The published pack stays unchanged until the user confirms an export or a pull request.

## The five-step loop

1. Clarify the change. The user says what should happen differently, for example "refer a submission when total insured value is above five million."
2. Read the current pack. The studio looks up the pack, and the lake table only when the field mapping is unclear.
3. Stage the draft and check it. The studio writes the draft, runs the rule checks, and corrects errors before it reports back.
4. Show the before-and-after routes. The studio replays sample cases and reports which routes changed. It does not show customer rows.
5. Wait for a yes. A patch or a pull request is created only after the user confirms. Opening a pull request also requires an approval prompt.

## What sits inside a pack

| Part | Business meaning |
|---|---|
| Pack identity | Which kind of case this pack owns, and which two reads start every intake: the case spine and the routing signals |
| Semantic Entity & Signal Manifest | The list of facts the router may use, with each fact's type and meaning |
| Playbook | The ordered questions and the action taken when a question matches |
| Catalog | The named reads and writes the pack is allowed to run |
| Examples and templates | Sample phrases and message text, when the pack has them |
| Sample cases | Fixture records used to preview a change without opening the live lake |

Operational copilots start work by calling intake on the pack's spine label and signals label. Pack Studio does not replace that path. It edits the pack those copilots later load.

## The ontology is a compile-time manifest

The ontology in each pack is a Semantic Entity & Signal Manifest. It is the single source of truth for the facts on a case. Underwriting keeps that manifest in `ontology/submissions.json`. Claims keeps it in `ontology/claims.json`. The pack file names the manifest path, so the studio always reads the file the pack declares.

The manifest lists fields such as total insured value, flood-plain status, or whether a police report is on file. Each field can carry a type, an allowed set of values, a default, a short description, and whether the fact comes from the spine or from the routing signals. A field may also carry an optional ontology identifier for documentation. That identifier is a label. The router does not look it up while a case is being decided.

"Compile-time" means the check happens while the pack is being prepared, not while a customer case is in flight. The studio and the compiler read the manifest, confirm that playbook questions use known fields, and, when a pack has SQL generation turned on, write the catalog SQL and the pack's field lists from that same manifest. The six current packs leave SQL generation off. For those packs the compiler reads the manifest as a glossary and does not rewrite the pack, the catalog, or the SQL.

There is no separate `fields.yaml`. A second field list would let the manifest and the pack drift apart. One file inside the pack is the source of truth.

### Why this is not an OWL reasoner, an RDF graph, or an Atlas join

A W3C OWL reasoner infers new facts from class rules at runtime. Pack Studio does not run a reasoner. A playbook question is true or false against the case facts already on the case document.

RDF triples store each fact as a subject-predicate-object statement and query that graph. The live packs store the case as a JSON document whose field names come from the manifest. An older RDF and SPARQL runtime exists on a separate branch. It is not the router Pack Studio edits.

A runtime Atlas join would ask a catalog, on each case, what a table or column means and then follow an ontology identifier to assemble the case. The operational path does not do that. Intake reads the named spine and signals for one entry id, builds the case from the manifest field names, and routes from the playbook. Atlas remains a deferred catalog concern. It does not choose the next step.

The practical result for a business owner is that a field means the same thing in the manifest, the playbook check, the sample case, and the route preview. If a draft question names a field the manifest does not define, the studio treats the draft as invalid and does not offer it for publication.

## How a draft is judged

The studio checks the draft before it talks about impact. A draft is valid only when it has no errors. Warnings can remain on a valid draft. One underwriting warning, for example, notes that a blocking question sits after the first parallel lane in the priority list. That warning does not block a threshold edit.

The studio also classifies the change:

| Tier | When it applies | What the business user does |
|---|---|---|
| Self-service | The draft changes the manifest, pack settings, playbook, catalog SQL, examples, templates, or sample cases | Review the route preview, then confirm a patch or pull request |
| Engineering required | The draft adds or changes handler code, names a coworker the operational bundle does not know, or creates a new pack | Hand the draft to engineering. The studio does not run unreviewed handler code against the live lake |

Sample-case replay compares the published pack with the draft. The receipt shows the old route, the new route, and how many cases moved from one step to another. Customer spine and signal rows stay out of that receipt.

## What stays outside Pack Studio

The claims, underwriting, financial-services, and voice copilots keep their current routing. Pack Studio does not ship inside those bundles. Publishing a self-service change still goes through a patch or a reviewed pull request. The live lake is read-only from the studio, and only when a host and credential are configured. With those left blank, the studio stays on the sample cases.
