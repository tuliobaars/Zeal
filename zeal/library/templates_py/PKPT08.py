# SPDX-License-Identifier: MIT
# Zeal: PKPT08
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')

# ADPC is not part of the app's data: synthetic example data for the same patients
adpc = z.tlg_example_data("ADPC", adsl)
adpc = z.df_explicit_na(adpc)

is_urine = z.grepl("urine", z.R("adpc$PARAM"), ignore_case=True)

adpc_plasma = z.R("adpc[!is_urine, , drop = FALSE]")

adpc_plasma = z.filter(adpc_plasma, "PARAM == PARAM[1]")
adpc_plasma = z.mutate(adpc_plasma, PARAM="droplevels(factor(PARAM))")

adpc_urine = z.R("adpc[is_urine, , drop = FALSE]")

z.R("if (nrow(adpc_urine)) adpc_urine <- adpc_urine %>% filter(PARAM == PARAM[1]) %>% mutate(PARAM = droplevels(factor(PARAM)))")

urine = z.R("if (nrow(adpc_urine)) adpc_urine else adpc_plasma")

cumulative = z.arrange(urine, "USUBJID", "NFRLT")
cumulative = z.group_by(cumulative, "USUBJID")
cumulative = z.mutate(cumulative, AVAL="cumsum(coalesce(AVAL, 0))")
cumulative = z.ungroup(cumulative)
cumulative = z.mutate(cumulative, NFRLT="factor(NFRLT)")

lyt = z.basic_table()
lyt = z.split_rows_by(lyt, "ARM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Treatment Group")
lyt = z.split_rows_by(lyt, "NFRLT", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="  Nominal Time")
lyt = z.analyze_vars_in_cols(lyt, vars="AVAL", stats=["n", "mean", "sd", "cv", "geom_mean", "geom_cv", "median", "min", "max"], labels={"n": "n", "mean": "Mean", "sd": "SD", "cv": "CV (%)", "geom_mean": "Geometric Mean", "geom_cv": "CV % Geometric Mean", "median": "Median", "min": "Minimum", "max": "Maximum"})

result = z.build_table(lyt, df=cumulative)

print(z.text(result))
