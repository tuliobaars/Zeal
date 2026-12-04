# SPDX-License-Identifier: MIT
# Zeal: LBT10
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL = z.datasets("ADSL")

adsl = z.filter(ADSL, 'SAFFL == "Y"')
adsl = z.df_explicit_na(adsl)

# ADHY is not part of the app's data: synthetic example data for the same patients
adhy = z.tlg_example_data("ADHY", adsl)
adhy = z.df_explicit_na(adhy)

# criteria relative to the upper limit of normal (ULN); criteria selected by parameter name
is_baseline = z.grepl("baseline", z.R("adhy$PARAM"), ignore_case=True)

keep = z.R('!is_baseline & grepl("BILI|Hy", adhy$PARAM, ignore.case = TRUE)')

z.R("if (!any(keep)) keep <- !is_baseline")

z.R("if (!any(keep)) keep <- rep(TRUE, nrow(adhy))")

liver = z.R("adhy[keep, , drop = FALSE]")
liver = z.mutate(liver, PARAM="droplevels(factor(PARAM))", MET='toupper(as.character(AVALC)) %in% c("Y", "YES", "POSITIVE")')
liver = z.var_relabel(liver, MET="Patients meeting the criterion post-baseline")

lyt = z.basic_table(show_colcounts=True)
lyt = z.split_cols_by(lyt, "ARM")
lyt = z.split_rows_by(lyt, "PARAM", split_fun=z.fn("drop_split_levels"), label_pos="topleft", split_label="Liver laboratory criterion")
lyt = z.count_patients_with_flags(lyt, "USUBJID", flag_variables="MET", denom="N_col")

result = z.build_table(lyt, df=liver, alt_counts_df=adsl)

print(z.text(result))
