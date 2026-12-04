# SPDX-License-Identifier: MIT
# Zeal: FDA Table 50
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADSL, ADAE = z.datasets("ADSL", "ADAE")

adsl = z.mutate(z.filter(ADSL, 'SAFFL == "Y"'), TRT01A="as.factor(TRT01A)")

adae = z.mutate(z.left_join(z.select(ADAE, '-any_of("AGEGR1")'), z.select(adsl, "USUBJID", "AGEGR1"), by="USUBJID"), TRT01A="as.factor(TRT01A)", SEXGR='"Sex, n (%)"', SEXGR1="as.factor(SEX)", AGEGR='"Age group, years, n(%)"', AGEGR1="as.factor(AGEGR1)", RACEGR='"Race, n(%)"', RACEGR1="as.factor(RACE)", ETHNICGR='"Ethnicity, n(%)"', ETHNICGR1="as.factor(ETHNIC)")

data = z.filter(adae, 'SAFFL == "Y"', 'TRTEMFL == "Y"', 'AESER == "Y"')

data_any_sae = z.mutate(z.filter(adae, 'AESER == "Y"'), AESER='"Any SAE, n(%)"')

tbl_any_sae = z.tbl_hierarchical(data=data_any_sae, denominator=adsl, id='"USUBJID"', by='"TRT01A"', variables='"AESER"', statistic=z.R('~"{n} ({p}%)"'), label=z.R('AESER ~ "Characteristic"'))

denom_sae = z.slice_head(data_any_sae, n=1, by="USUBJID")

tbl_sex = z.tbl_hierarchical(data=data, denominator=denom_sae, id='"USUBJID"', by='"TRT01A"', variables="c(SEXGR, SEXGR1)", include="SEXGR1", statistic=z.R('~"{n}/{N} ({p}%)"'))

tbl_agegr1 = z.tbl_hierarchical(data=data, denominator=denom_sae, id='"USUBJID"', by='"TRT01A"', variables="c(AGEGR, AGEGR1)", include="AGEGR1", statistic=z.R('~"{n}/{N} ({p}%)"'))

tbl_race = z.tbl_hierarchical(data=data, denominator=denom_sae, id='"USUBJID"', by='"TRT01A"', variables="c(RACEGR, RACEGR1)", include="RACEGR1", statistic=z.R('~"{n}/{N} ({p}%)"'))

tbl_ethnic = z.tbl_hierarchical(data=data, denominator=denom_sae, id='"USUBJID"', by='"TRT01A"', variables="c(ETHNICGR, ETHNICGR1)", include="ETHNICGR1", statistic=z.R('~"{n}/{N} ({p}%)"'))

result = z.modify_post_fmt_fun(z.remove_footnote_header(z.modify_indent(z.tbl_stack([tbl_any_sae, tbl_sex, tbl_agegr1, tbl_race, tbl_ethnic]), '"label"', rows='!(variable %in% c("..ard_hierarchical_overall..", "AESER", "SEXGR", "AGEGR", "RACEGR", "ETHNICGR"))'), columns="everything()"), fmt_fun=z.R('~ifelse(. == "0/0 (NA%)", "0 (0%)", .)'), columns="all_stat_cols()")

ard_result = z.R("gtsummary::gather_ard(tbl_any_sae)$tbl_hierarchical")

print(z.text(result))
