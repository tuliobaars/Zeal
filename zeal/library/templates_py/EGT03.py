# SPDX-License-Identifier: MIT
# Zeal: EGT03
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADEG = z.datasets("ADEG")

adeg = z.filter(ADEG, 'SAFFL == "Y"', 'PARAMCD == "HR"', 'AVISIT == "POST-BASELINE MINIMUM"')
adeg = z.mutate(adeg, ANRIND='factor(as.character(ANRIND), levels = c("LOW", "NORMAL", "HIGH"))', BNRIND='factor(as.character(BNRIND), levels = c("LOW", "NORMAL", "HIGH"))')
adeg = z.var_relabel(adeg, BNRIND="Baseline Reference Range Indicator")
adeg = z.df_explicit_na(adeg)

# rows: baseline category; columns: minimum post-baseline category
lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ANRIND")
lyt = z.split_rows_by(lyt, "ARM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Treatment arm")
lyt = z.add_rowcounts(lyt)
lyt = z.analyze_vars(lyt, "BNRIND", denom="N_row", stats="count_fraction", show_labels="hidden")
lyt = z.append_topleft(lyt, "  Baseline Reference Range Indicator")

result = z.build_table(lyt, df=adeg)

print(z.text(result))
