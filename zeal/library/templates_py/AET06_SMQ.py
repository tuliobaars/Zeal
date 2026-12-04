# SPDX-License-Identifier: MIT
# Zeal: AET06_SMQ
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.mutate(adsl, SEX="droplevels(factor(SEX))")
adsl = z.df_explicit_na(adsl)

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')
adae = z.mutate(adae, SEX="factor(as.character(SEX), levels = levels(adsl$SEX))")

adae_smq = z.bind_rows(z.R("adae %>% filter(!is.na(SMQ01NAM)) %>% mutate(SMQ = as.character(SMQ01NAM))"), z.R("adae %>% filter(!is.na(SMQ02NAM)) %>% mutate(SMQ = as.character(SMQ02NAM))"), z.R("adae %>% filter(!is.na(CQ01NAM)) %>% mutate(SMQ = as.character(CQ01NAM))"))
adae_smq = z.mutate(adae_smq, SMQ="factor(SMQ)")
adae_smq = z.var_relabel(adae_smq, SMQ="Standardized MedDRA Query")
adae_smq = z.df_explicit_na(adae_smq)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.split_cols_by(lyt, "SEX")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one adverse event", "nonunique": "Total number of events"})
lyt = z.split_rows_by(lyt, "SMQ", child_labels="visible", nested=False, split_fun=z.fn("drop_split_levels"), indent_mod=-1, label_pos="topleft", split_label="Standardized MedDRA Query")
lyt = z.summarize_num_patients(lyt, var="USUBJID", stats=["unique", "nonunique"], labels={"unique": "Total number of patients with at least one adverse event", "nonunique": "Total number of events"})
lyt = z.count_occurrences(lyt, vars="AEDECOD", indent_mods=-1)
lyt = z.append_topleft(lyt, "  Dictionary-Derived Term")

result = z.build_table(lyt, df=adae_smq, alt_counts_df=adsl)
result = z.prune_table(result)
result = z.sort_at_path(result, path=["SMQ", "*", "AEDECOD"], scorefun=z.fn("score_occurrences"))

print(z.text(result))
