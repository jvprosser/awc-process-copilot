Right now, your Subrogation Agent is only exercising the read half of the pattern (`get_subrogation_view`), even though the claims playbook already routes both `R4.1` (`OpenSubrogationCase`) and `R4.3` (`PursueSubrogationRecovery`) to it.

Because you already have `run_named_write` (with AWC `Ask`/Plan Mode approvals), `save_entry_artifact`, and CEL probes, you can expand it into a real operational specialist without letting the LLM invent rules.

### 1. Immediate Wins (Reuse Patterns You Already Built)

* **Open the subrogation case in Trino (`open_subrogation_case` write):** For `R4.1`, instead of only auditing, add a `run_named_write` label that inserts a new `subrogation_case` row with `OPEN` status, calculated `demand_amount`, and `statute_limitations_date`—gated behind AWC's `Ask` approval card so a human approves the write.


* **Draft Subrogation Demand & Notice Letters (`save_entry_artifact`):** Mirror your `LitigationSupport` and `RequestPoliceReport` `letter_on_request` pattern. Have the agent pull `get_pd_view` (police report narrative + fault determination) alongside `get_subrogation_view` to draft:


* **Notice of Subrogation** to the adverse carrier (putting them on formal notice).
* **Formal Demand Letter** itemizing paid loss, insured deductible, and `adverse_fault_percent`.


* **Policyholder Deductible Update** explaining recovery status.


* **Statute of Limitations (SOL) Escalation (new CEL probe `R4.2`):** `get_subrogation_view` already selects `statute_limitations_date`. Mirror Litigation's `R1.2b` (`EscalateDiscovery` > 90 days) by adding a CEL probe that fires when `statute_limitations_date` is within 60–90 days and `recovered_amount` is still null/zero, creating an urgent `ESCALATE_SOL` task via `create_subrogation_task`.



### 2. Higher-Value Subrogation Workflows (Next Iteration)

* **Recoverable Demand & Economic Viability Check:** Expand `get_subrogation_view` to join `claim_payment`, `policy_coverage.deductible_amount`, and `fault_determination.adverse_fault_percent`. Have a CEL probe check whether `(paid_loss + deductible) * adverse_fault_percent` clears a minimum pursuit threshold—auto-waiving uneconomical small-dollar recoveries (with audit) instead of wasting adjuster time.


* **Demand Aging & Arbitration Packet Prep:** Add a probe for cases stuck in `DEMANDED` or `NEGOTIATING` past 60 days with no recovery. The agent can generate an **Arbitration Forums contention summary** (synthesizing police narrative, fault basis, and damages) and log a `REFER_ARBITRATION` task.
* **Counter-Offer Triage:** If an adverse carrier responds with a partial offer (e.g., offering 75% on a 100% adverse-fault claim), the agent can compare the offer against the playbook's settlement authority band—recommending acceptance if within tolerance or escalating to `HumanReviewAgent` if outside.
* **Pro-Rata Deductible Reimbursement Trigger:** Once a recovery posts (`recovered_amount > 0`), calculate the insured's pro-rata share of the deductible and emit a task/audit event for settlement disbursement and subrogation closeout.

Which of these would you like to add to `packs/claims/` first—the `open_subrogation_case` write + demand letter drafting, or the Statute of Limitations (`R4.2`) escalation probe?