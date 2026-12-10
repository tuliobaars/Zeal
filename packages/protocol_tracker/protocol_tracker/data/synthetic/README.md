# Synthetic data (single home)

Every synthetic artifact shipped with the tracker lives in this folder. **All names, products,
sponsors, people and data are fictitious** and exist only for demos and software testing.
Access from code: `protocol_tracker.synthetic.SYNTHETIC_DIR` / `synthetic_document(name)`.

| File | Purpose |
|---|---|
| `study_profiles.json` | 6 therapeutic study profiles used by `seed` / `quickstart` / `studies create --profile` |
| `acme_onc_402_protocol_v1.md` / `.docx` | Clinical Study Protocol v1.0 for ACME-ONC-402 (2 arms, 450 participants) |
| `acme_onc_402_protocol_v2.md` / `.docx` | Amendment 1 (v2.0): third arm, 520 participants, new DoR endpoint, Per-Protocol population, milestones moved ~3 months |
| `acme_onc_402_sap_v1.md` / `.docx` | Statistical Analysis Plan v1.0: analysis sets, datasets, 8 planned TLG outputs |
| `acme_onc_402_sap_v2.md` / `.docx` | SAP v2.0: adds T-14.2.1.1 (PP sensitivity) and T-14.2.3 (DoR, no template), retitles T-14.3.1, drops F-14.2.2 |
| `build_docx.py` | Regenerates the `.docx` files from the Markdown sources (needs `pandoc` and `soffice`) |

The `.md` files are the source of truth. The `v1` Word files are produced by pandoc, and the
`v2` Word files by pandoc followed by a LibreOffice round-trip, so the stdlib DOCX reader is
exercised against two independent real-world producers. The tests assert that each Markdown
file and its Word rendition parse identically.

Try the full versioning workflow:

```bash
S=protocol_tracker/data/synthetic
python3 -m protocol_tracker protocol import $S/acme_onc_402_protocol_v1.md
python3 -m protocol_tracker protocol import $S/acme_onc_402_sap_v1.docx
python3 -m protocol_tracker deliverables list --study ACME-ONC-402        # move some outputs along the workflow
python3 -m protocol_tracker protocol import $S/acme_onc_402_protocol_v2.docx --dry-run
python3 -m protocol_tracker protocol import $S/acme_onc_402_protocol_v2.docx
python3 -m protocol_tracker protocol import $S/acme_onc_402_sap_v2.md
python3 -m protocol_tracker protocol diff --study ACME-ONC-402 --type sap
python3 -m protocol_tracker flags list --study ACME-ONC-402
```
