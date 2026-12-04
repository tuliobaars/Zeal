# SPDX-License-Identifier: MIT
# Zeal: ADAT04B
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADAB is not part of the app's data: synthetic example data for the same patients
adab = z.tlg_example_data("ADAB", adsl)
adab = z.df_explicit_na(adab)

# the example data may have no AVISIT: use VISIT, else one group for all visits
z.R('if (!"AVISIT" %in% names(adab)) adab$AVISIT <- if ("VISIT" %in% names(adab)) adab$VISIT else "All visits"')

keep = z.grepl("neutraliz|NAb", z.R("adab$PARAM"), ignore_case=True)

z.R("if (!any(keep)) keep <- rep(TRUE, nrow(adab))")

anl = z.R("adab[keep, , drop = FALSE]")
anl = z.mutate(anl, PARAM="droplevels(factor(PARAM))", AVALC="droplevels(factor(AVALC))", AVISIT="droplevels(factor(AVISIT))")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Parameter")
lyt = z.split_rows_by(lyt, "AVISIT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Visit")
lyt = z.count_occurrences(lyt, vars="AVALC")
lyt = z.append_topleft(lyt, "    Result")

result = z.build_table(lyt, df=anl, alt_counts_df=adsl)
result = z.prune_table(result)

print(z.text(result))
