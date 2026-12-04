# SPDX-License-Identifier: MIT
# Zeal: FDA Figure 14
# The R blocks, run in Python by Zeal's TLG runtime (zeal.tlg): no R needed.
from zeal.tlg import api as z

ADVS = z.datasets("ADVS")

df = z.summarise(z.filter(ADVS, 'SAFFL == "Y"', 'PARAMCD == "SYSBP"', 'ONTRTFL == "Y" | ABLFL == "Y"'), n="n()", mean="mean(AVAL, na.rm = TRUE)", sd="sd(AVAL, na.rm = TRUE)", se="sd/sqrt(n)", ci_lwr="mean - qt(0.975, df = pmax(n - 1, 1)) * se", ci_upr="mean + qt(0.975, df = pmax(n - 1, 1)) * se", by="c(ARM, AVISIT)")

pd = z.position_dodge(0.3)

result = z.ggplot(df, z.aes(x="AVISIT", y="mean", group="ARM", color="ARM"))
result = result + z.geom_line(position=pd)
result = result + z.geom_point(position=pd)
result = result + z.geom_errorbar(z.aes(ymin="ci_lwr", ymax="ci_upr"), width=0.2, position=pd)
result = result + z.labs(title="Mean and 95% Confidence Interval of Systolic Blood Pressure Over Time", x="Visit", y="Systolic Blood Pressure")
result = result + z.theme_bw()
result = result + z.theme(z.arg("legend.position", "bottom"), z.arg("legend.title", z.element_blank()), z.arg("axis.text.x", z.element_text(angle=30.0, hjust=1.0)))

print(z.text(result))
