# SPDX-License-Identifier: MIT
# Zeal: EGT04
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADEG = z.datasets("ADEG")

# worst post-baseline interpretation per patient versus baseline interpretation
adeg = z.filter(ADEG, 'SAFFL == "Y"', 'PARAMCD == "ECGINTP"', 'ONTRTFL == "Y"')
adeg = z.group_by(adeg, "USUBJID")
adeg = z.mutate(adeg, WORST='ifelse(any(AVALC == "ABNORMAL"), "ABNORMAL", "NORMAL")')
adeg = z.slice(adeg, "1")
adeg = z.ungroup(adeg)
adeg = z.mutate(adeg, BASEC='factor(as.character(BASEC), levels = c("NORMAL", "ABNORMAL"))', WORST='factor(WORST, levels = c("NORMAL", "ABNORMAL"))')
adeg = z.var_relabel(adeg, BASEC="Baseline", WORST="Worst post-baseline")
adeg = z.df_explicit_na(adeg)

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.split_cols_by(lyt, "WORST")
lyt = z.analyze_vars(lyt, "BASEC", stats="count_fraction", var_labels="Baseline", show_labels="visible")
lyt = z.append_topleft(lyt, "ECG interpretation")

result = z.build_table(lyt, df=adeg)

print(z.text(result))
