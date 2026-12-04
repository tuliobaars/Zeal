# SPDX-License-Identifier: MIT
"""Functions of base R and of the packages the {cards} code attaches or
always has (Gen 4's ard_packages() asked R for getNamespaceExports()):
a function of the kept R code outside these sets comes from tern, whose
package the ARD code then still attaches. The common exports of each
package, and every function the 139 templates use (classified by hand)."""

_BASE = """! != $ $<- %% %*% %/% %in% %o% %x% & && ( * + - / : :: ::: < <- <<- <= = == > >= @ [ [[ [<- ^ { | || ~
abs all any anyNA append apply array as.Date as.POSIXct as.character as.data.frame as.double as.factor as.integer
as.list as.logical as.matrix as.numeric as.vector attr attributes basename by c cat cbind ceiling character
colMeans colnames colSums cumsum cumprod cummax cummin cut data.frame diff dim do.call droplevels duplicated
else endsWith environment exp expand.grid factor file.path floor for format formatC function get gsub
identical ifelse if integer interaction intersect invisible is.character is.factor is.finite is.logical
is.na is.null is.numeric isTRUE isFALSE lapply length levels list log log10 log2 logical mapply match max
mean merge min missing nchar ncol nlevels nrow numeric order outer paste paste0 pmax pmin print prod
quantile range rank rbind regmatches rep rep_len return rev rm round rownames rowSums rowMeans sample
sapply seq seq_along seq_len set.seed setdiff signif sort split sprintf sqrt startsWith stop strsplit
structure sub subset substr substring sum switch t table tabulate tolower toupper trimws trunc union
unique unlist unname unsplit vapply vector which which.max which.min while with within xor nlevels
Sys.Date Sys.time months weekdays julian difftime rowsum tapply mode class inherits names setNames"""
_STATS = """sd var median quantile reorder aggregate na.omit setNames lm glm coef confint predict residuals
fitted anova t.test wilcox.test chisq.test fisher.test binom.test prop.test cor cov model.matrix
model.frame formula as.formula relevel rnorm runif rbinom qnorm pnorm qt pt weighted.mean ecdf density"""
_UTILS = """head tail str read.csv write.csv combn modifyList capture.output packageVersion"""
_DPLYR = """%>% across add_count add_row all_of any_of anti_join arrange bind_cols bind_rows c_across case_match
case_when coalesce contains count cross_join cumall cumany cummean dense_rank desc distinct ends_with
everything filter first full_join group_by group_map group_split if_all if_any if_else inner_join lag
last last_col lead left_join matches min_rank mutate n n_distinct na_if near nest_by nth num_range
one_of pick pull recode relocate rename rename_with right_join row_number rowwise select semi_join
slice slice_head slice_max slice_min slice_sample slice_tail starts_with summarise summarize tally
transmute ungroup where"""
_TIDYR = """pivot_longer pivot_wider complete expand fill drop_na replace_na separate unite nest unnest crossing
nesting separate_wider_delim"""
_GGPLOT2 = """aes after_stat coord_cartesian coord_flip element_blank element_line element_rect element_text
facet_grid facet_wrap geom_abline geom_bar geom_boxplot geom_col geom_errorbar geom_errorbarh geom_hline
geom_histogram geom_jitter geom_line geom_point geom_ribbon geom_smooth geom_step geom_text geom_vline
ggplot ggtitle guide_legend guides labs margin position_dodge position_jitter scale_colour_manual
scale_color_manual scale_fill_manual scale_x_continuous scale_x_discrete scale_y_continuous scale_y_log10
stat_summary theme theme_bw theme_classic theme_minimal unit xlab ylab vars"""

R_KNOWN = {
    "base": set(_BASE.split()), "stats": set(_STATS.split()), "utils": set(_UTILS.split()),
    "dplyr": set(_DPLYR.split()), "tidyr": set(_TIDYR.split()), "ggplot2": set(_GGPLOT2.split()),
}
