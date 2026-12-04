# SPDX-License-Identifier: MIT
# Zeal: RMPT06
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

adae = z.filter(ADAE, 'SAFFL == "Y"', 'ANL01FL == "Y"')

# one record per patient with AE flags (patients without AE: FALSE)
ae_flags = z.group_by(adae, "USUBJID")
ae_flags = z.summarise(ae_flags, ANY="TRUE", SER='any(AESER == "Y")', FATAL='any(AESDTH == "Y")', RESOLVED='all(AEOUT %in% c("RECOVERED/RESOLVED", "RECOVERED/RESOLVED WITH SEQUELAE"))', WORSTGR="max(as.integer(as.character(AETOXGR)), na.rm = TRUE)", groups="drop")

anl = z.left_join(adsl, ae_flags, by="USUBJID")
anl = z.mutate(anl, "across(c(ANY, SER, FATAL), ~coalesce(.x, FALSE))", RESOLVED="coalesce(ANY & RESOLVED, FALSE)", WORSTGR='factor(WORSTGR, levels = 1:5, labels = paste("Grade", 1:5))')
anl = z.df_explicit_na(anl)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ACTARM")
lyt = z.add_overall_col(lyt, label="All Patients")
lyt = z.estimate_proportion(lyt, vars="ANY", method="clopper-pearson", table_names="any", labels={"n_prop": "Patients with at least one AE"})
lyt = z.estimate_proportion(lyt, vars="SER", method="clopper-pearson", table_names="ser", labels={"n_prop": "Patients with at least one serious AE"})
lyt = z.estimate_proportion(lyt, vars="FATAL", method="clopper-pearson", table_names="fatal", labels={"n_prop": "Patients with at least one fatal AE"})
lyt = z.estimate_proportion(lyt, vars="RESOLVED", method="clopper-pearson", table_names="resolved", labels={"n_prop": "Patients with all AEs resolved"})
lyt = z.analyze_vars(lyt, "WORSTGR", var_labels="Highest NCI CTCAE grade", stats="count_fraction", show_labels="visible")

result = z.build_table(lyt, df=anl)

print(z.text(result))
