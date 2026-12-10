# SPDX-License-Identifier: MIT
# Zeal SDTM block library for R (base R only, no packages).
#
# Every Zeal block has one function here with the same rules as the Python block
# (zeal_sdtm.sdtm, zeal_sdtm.sdtm_domains, zeal_sdtm.adam). The code generator
# (zeal_sdtm.codegen) copies only the sections a pipeline uses into the script.
# A section starts at a line "#' @zeal <name> <needs...>" and runs to the next one.

#' @zeal zl_core
zl_stop <- function(...) stop(paste0(...), call. = FALSE)
zl_note <- function(...) message("note: ", paste0(...))
zl_missing <- function(x) {
  if (is.character(x)) is.na(x) | trimws(x) == "" else is.na(x)
}
zl_blank <- function(x) {
  if (is.character(x)) x[!is.na(x) & trimws(x) == ""] <- NA
  x
}
zl_text <- function(x) {
  x <- trimws(as.character(x))
  x[!is.na(x) & x == ""] <- NA
  x
}
zl_upper <- function(x) toupper(zl_text(x))
zl_col <- function(df, col) if (col %in% names(df)) df[[col]] else rep(NA_character_, nrow(df))
zl_need <- function(df, cols, what) {
  miss <- setdiff(cols, names(df))
  if (length(miss)) zl_stop(what, " is missing columns: ", paste(miss, collapse = ", "))
}
zl_frame <- function(n, cols) {
  out <- lapply(cols, function(c) rep(NA_character_, n))
  names(out) <- cols
  as.data.frame(out, stringsAsFactors = FALSE, check.names = FALSE)
}
zl_yn <- function(x, allow_blank = FALSE) {
  u <- zl_upper(x)
  out <- u
  out[u %in% c("Y", "YES", "TRUE", "1")] <- "Y"
  out[u %in% c("N", "NO", "FALSE", "0")] <- "N"
  if (!allow_blank) out[is.na(u)] <- "N"
  out
}
zl_num <- function(x, what = "value", who = NULL) {
  txt <- trimws(as.character(x))
  miss <- is.na(txt) | txt == ""
  val <- suppressWarnings(as.numeric(txt))
  bad <- !miss & (is.na(val) | is.infinite(val))
  if (any(bad)) {
    i <- which(bad)[1]
    zl_stop("invalid ", what, if (!is.null(who)) paste0(" for subject ", who[i]) else "", ": '", x[i], "'")
  }
  val[miss] <- NA
  val
}
zl_int <- function(x, what = "value", who = NULL) {
  val <- zl_num(x, what, who)
  bad <- !is.na(val) & val != trunc(val)
  if (any(bad)) {
    i <- which(bad)[1]
    zl_stop("invalid ", what, if (!is.null(who)) paste0(" for subject ", who[i]) else "", ": '", x[i], "'")
  }
  as.integer(val)
}
zl_num_or_na <- function(x) suppressWarnings(as.numeric(trimws(as.character(x))))
zl_fmt_num <- function(x) {
  out <- rep(NA_character_, length(x))
  ok <- !is.na(x)
  whole <- ok & x == trunc(x)
  out[whole] <- sprintf("%.0f", x[whole])
  out[ok & !whole] <- sprintf("%.10g", x[ok & !whole])
  out
}
# round half away from zero (SAS / CDISC convention), as Python Decimal ROUND_HALF_UP
zl_round <- function(x, digits = 0) {
  z <- round(abs(x) * 10^digits, 9)
  sign(x) * floor(z + 0.5) / 10^digits
}
zl_order <- function(keys) do.call(order, c(unname(keys), list(method = "radix", na.last = TRUE)))
zl_seq_within <- function(group) as.integer(ave(seq_along(group), group, FUN = seq_along))
zl_usubjid <- function(study, site, subj) {
  if (!length(study)) return(character(0))
  parts <- cbind(study, site, subj)
  apply(parts, 1, function(p) paste(p[!is.na(p) & p != ""], collapse = "-"))
}
zl_link <- function(data, dm) {
  key_raw <- paste(zl_upper(data$SITE_ID), zl_upper(data$SUBJECT_ID), sep = "\r")
  key_dm <- paste(zl_upper(dm$SITEID), zl_upper(dm$SUBJID), sep = "\r")
  i <- match(key_raw, rev(key_dm))
  i <- ifelse(is.na(i), NA_integer_, length(key_dm) + 1L - i)
  sid <- zl_upper(data$STUDY_ID)
  built <- zl_usubjid(sid, zl_upper(data$SITE_ID), zl_upper(data$SUBJECT_ID))
  dm_sid <- zl_text(dm$STUDYID)[i]
  list(
    i = i,
    studyid = ifelse(is.na(i), sid, ifelse(is.na(dm_sid), sid, dm_sid)),
    usubjid = ifelse(is.na(i), built, as.character(dm$USUBJID[i])),
    unmatched = unique(built[is.na(i)])
  )
}
zl_ct_problems <- function(data, ct) {
  out <- character(0)
  for (col in names(ct)) {
    if (!col %in% names(data)) next
    v <- as.character(data[[col]])
    bad <- sort(unique(v[!zl_missing(v) & !v %in% ct[[col]]]), method = "radix")
    if (length(bad)) out <- c(out, paste0(col, " outside controlled terminology: ", paste(head(bad, 5), collapse = ", ")))
  }
  out
}
zl_missing_problems <- function(data, cols) {
  out <- character(0)
  for (c in cols) {
    n <- sum(zl_missing(data[[c]]))
    if (n) out <- c(out, paste0(c, " is missing for ", n, " record(s)"))
  }
  out
}
zl_dup_problem <- function(data, keys, domain) {
  d <- duplicated(data[keys])
  if (!any(d)) return(character(0))
  paste0(domain, " has ", sum(d), " duplicate record(s) for ", paste(keys, collapse = " + "))
}
zl_check <- function(problems) if (length(problems)) zl_stop(paste(unique(problems), collapse = "; "))
zl_read_csv <- function(path) {
  if (!file.exists(path)) zl_stop("input file not found: ", path)
  read.csv(path, colClasses = "character", na.strings = "", check.names = FALSE, encoding = "UTF-8")
}
zl_write_csv <- function(df, path) {
  out <- df
  for (c in names(out)) {
    if (inherits(out[[c]], "Date")) out[[c]] <- format(out[[c]], "%Y-%m-%d")
    if (is.numeric(out[[c]])) out[[c]] <- zl_fmt_num(out[[c]])
  }
  write.csv(out, path, row.names = FALSE, na = "")
}

#' @zeal zl_dates zl_core
ZL_ISO <- "^[0-9]{4}(-[0-9]{2}(-[0-9]{2}(T[0-9]{2}:[0-9]{2}(:[0-9]{2})?)?)?)?$"
zl_iso_ok <- function(x) {
  s <- trimws(as.character(x))
  ok <- zl_missing(x)
  chk <- !ok & grepl(ZL_ISO, s)
  n <- nchar(s)
  mo <- suppressWarnings(as.integer(substr(s, 6, 7)))
  hh <- suppressWarnings(as.integer(substr(s, 12, 13)))
  mi <- suppressWarnings(as.integer(substr(s, 15, 16)))
  ss <- suppressWarnings(as.integer(substr(s, 18, 19)))
  d <- suppressWarnings(as.Date(substr(s, 1, 10), format = "%Y-%m-%d"))
  chk <- chk & (n < 7 | (!is.na(mo) & mo >= 1 & mo <= 12))
  chk <- chk & (n < 10 | (!is.na(d) & format(d, "%Y-%m-%d") == substr(s, 1, 10)))
  chk <- chk & (n < 16 | (hh <= 23 & mi <= 59))
  chk <- chk & (n < 19 | ss <= 59)
  ok | chk
}
ZL_MONTHS <- c(JAN = 1, FEB = 2, MAR = 3, APR = 4, MAY = 5, JUN = 6, JUL = 7, AUG = 8, SEP = 9, OCT = 10, NOV = 11, DEC = 12)
zl_iso <- function(x) {
  t <- zl_text(x)
  out <- t
  iso_like <- sub("^([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{2}:[0-9]{2})", "\\1T\\2", t)
  is_iso <- !is.na(t) & grepl(ZL_ISO, iso_like)
  out[is_iso] <- iso_like[is_iso]
  re <- "^([0-9]{1,2}|UNK?|UK|XX)[-/ ]?([A-Z]{3}|UNK?|UK|XXX)[-/ ]?([0-9]{4})(?:[ T:]([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)?$"
  for (i in which(!is.na(t) & !is_iso)) {
    m <- regmatches(t[i], regexec(re, t[i], perl = TRUE, ignore.case = TRUE))[[1]]
    if (!length(m)) next
    day <- toupper(m[2]); mon <- toupper(m[3]); year <- m[4]
    if (mon %in% c("UNK", "UN", "UK", "XXX")) { out[i] <- year; next }
    if (!mon %in% names(ZL_MONTHS)) next
    v <- sprintf("%s-%02d", year, ZL_MONTHS[[mon]])
    if (!day %in% c("UN", "UK", "UNK", "XX")) {
      v <- sprintf("%s-%02d", v, as.integer(day))
      if (!is.na(m[5]) && nzchar(m[5])) v <- paste0(v, "T", m[5], ":", m[6], if (nzchar(m[7])) paste0(":", m[7]) else "")
    }
    out[i] <- v
  }
  out
}
# complete, valid dates: list(date = "YYYY-MM-DD", dtm = "YYYY-MM-DD HH:MM:SS", time = has a time)
zl_parts <- function(x) {
  s <- trimws(as.character(x))
  ok <- !zl_missing(x) & zl_iso_ok(x) & nchar(s) >= 10
  date <- ifelse(ok, substr(s, 1, 10), NA)
  has_time <- ok & nchar(s) >= 16
  tm <- ifelse(has_time, paste0(substr(s, 12, 16), ":", ifelse(nchar(s) >= 19, substr(s, 18, 19), "00")), "00:00:00")
  list(ok = ok, date = date, dtm = ifelse(ok, paste(date, tm), NA), time = has_time)
}
zl_study_day <- function(dtc, ref) {
  a <- zl_parts(dtc); b <- zl_parts(ref)
  d <- as.integer(as.Date(a$date, format = "%Y-%m-%d") - as.Date(b$date, format = "%Y-%m-%d"))
  ifelse(is.na(d), NA_integer_, ifelse(d >= 0L, d + 1L, d))
}
zl_on_or_before <- function(dtc, ref) {
  a <- zl_parts(dtc); b <- zl_parts(ref)
  res <- rep(NA, length(a$ok))
  ok <- a$ok & b$ok
  same <- ok & a$date == b$date
  res[ok & !same] <- (a$date < b$date)[ok & !same]
  res[same] <- ifelse((a$time & b$time)[same], (a$dtm <= b$dtm)[same], TRUE)
  res
}
zl_iso_problems <- function(data, cols) {
  out <- character(0)
  for (c in intersect(cols, names(data))) {
    v <- data[[c]]
    bad <- sort(unique(as.character(v[!zl_iso_ok(v)])), method = "radix")
    if (length(bad)) out <- c(out, paste0(c, " is not ISO 8601: ", paste(head(bad, 5), collapse = ", ")))
  }
  out
}
# ADaM date parsing (adam.parse_dtc): datetime text "YYYY-MM-DDTHH:MM:SS" with date / time imputation flags
zl_parse_dtc <- function(x, time = "first", date_imputation = "none") {
  s <- trimws(as.character(x))
  n <- length(s)
  dtm <- rep(NA_character_, n); dflag <- rep(NA_character_, n); tflag <- rep(NA_character_, n)
  re <- "^([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2})(?:T([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)?)?)?$"
  for (i in which(!zl_missing(x))) {
    m <- regmatches(s[i], regexec(re, s[i], perl = TRUE))[[1]]
    if (!length(m)) zl_stop("not an ISO 8601 date: '", x[i], "'")
    y <- m[2]; mo <- m[3]; d <- m[4]; hh <- m[5]; mi <- m[6]; ss <- m[7]
    if (!nzchar(d)) {
      if (date_imputation != "first") next
      dflag[i] <- if (!nzchar(mo)) "M" else "D"
      if (!nzchar(mo)) mo <- "01"
      d <- "01"
    }
    if (!nzchar(hh)) {
      tflag[i] <- "H"
      if (time == "first") { hh <- "00"; mi <- "00"; ss <- "00" } else { hh <- "23"; mi <- "59"; ss <- "59" }
    } else if (!nzchar(ss)) {
      ss <- if (time == "first") "00" else "59"
    }
    if (is.na(as.Date(paste(y, mo, d, sep = "-"), format = "%Y-%m-%d"))) zl_stop("invalid date: '", x[i], "'")
    dtm[i] <- sprintf("%s-%s-%sT%s:%s:%s", y, mo, d, hh, mi, ss)
  }
  list(dtm = dtm, date = as.Date(substr(dtm, 1, 10), format = "%Y-%m-%d"), dflag = dflag, tflag = tflag)
}
zl_as_date <- function(x) {
  if (inherits(x, "Date")) return(x)
  x <- as.character(x)
  out <- rep(as.Date(NA), length(x))
  ok <- !zl_missing(x)
  if (any(ok)) out[ok] <- zl_parse_dtc(x[ok])$date
  out
}
zl_adam_day <- function(d, ref) {
  delta <- as.integer(zl_as_date(d) - zl_as_date(ref))
  ifelse(is.na(delta), NA_integer_, ifelse(delta >= 0L, delta + 1L, delta))
}

#' @zeal zl_tidy zl_core
# trim every text column; put the domain's controlled-term columns in upper case
zl_tidy <- function(df, domain) {
  coded <- ZL_CODED[[domain]]
  for (c in names(df)) {
    if (!is.character(df[[c]])) next
    v <- trimws(df[[c]])
    if (c %in% coded) v <- toupper(v)
    df[[c]] <- v
  }
  df
}

#' @zeal zl_terms zl_core
ZL_SEV <- c(MILD = "MILD", "GRADE 1" = "MILD", "1" = "MILD", MODERATE = "MODERATE", MOD = "MODERATE",
            "GRADE 2" = "MODERATE", "2" = "MODERATE", SEVERE = "SEVERE", SEV = "SEVERE", "GRADE 3" = "SEVERE",
            "3" = "SEVERE", "4" = "SEVERE", "5" = "SEVERE")
zl_sev <- function(x) {
  u <- zl_upper(x)
  ifelse(is.na(u), NA, ifelse(u %in% names(ZL_SEV), ZL_SEV[u], u))
}
ZL_UNITS <- c("U/L" = "U/L", "MG/DL" = "mg/dL", "G/DL" = "g/dL", "G/L" = "g/L", "UMOL/L" = "umol/L",
              "\u00b5MOL/L" = "umol/L", MG = "mg", MILLIGRAM = "mg", MILLIGRAMS = "mg")
zl_unit <- function(x, units = ZL_UNITS) {
  t <- zl_text(x)
  u <- toupper(t)
  ifelse(is.na(t), NA, ifelse(u %in% names(units), units[u], t))
}

#' @zeal sdtm_dm_from_raw zl_core
ZL_SEX <- c(M = "M", MALE = "M", F = "F", FEMALE = "F", U = "U", UNKNOWN = "U", UNDIFFERENTIATED = "U")
sdtm_dm_from_raw <- function(data, study_id = NULL) {
  zl_need(data, ZL_RAW_REQUIRED$RAW_DM, "RAW_DM")
  n <- nrow(data)
  sid <- if (!is.null(study_id) && !zl_missing(study_id)) rep(zl_upper(study_id), n) else zl_upper(data$STUDY_ID)
  site <- zl_upper(data$SITE_ID); subj <- zl_upper(data$SUBJECT_ID)
  usubjid <- zl_usubjid(sid, site, subj)
  age <- zl_int(data$AGE_YRS, "AGE_YRS", usubjid)
  dups <- unique(usubjid[duplicated(usubjid)])
  if (length(dups)) zl_stop("RAW_DM has duplicate subject keys: ", paste(head(sort(dups, method = "radix"), 5), collapse = ", "))
  sex <- zl_upper(data$SEX_RAW)
  sex <- ifelse(is.na(sex), "U", ifelse(sex %in% names(ZL_SEX), ZL_SEX[sex], sex))
  dthfl <- zl_yn(data$DEATH_FLAG, allow_blank = TRUE)
  dthfl <- ifelse(!is.na(dthfl) & dthfl == "Y", "Y", NA)
  data.frame(
    STUDYID = sid, DOMAIN = rep("DM", n), USUBJID = usubjid, SUBJID = subj, SITEID = site,
    INVID = zl_upper(zl_col(data, "INVESTIGATOR_ID")), AGE = age, AGEU = ifelse(is.na(age), NA, "YEARS"),
    SEX = unname(sex), RACE = zl_upper(data$RACE_RAW), ETHNIC = zl_upper(data$ETHNIC_RAW),
    COUNTRY = zl_upper(data$COUNTRY_ISO3), ARMCD = zl_upper(data$PLANNED_ARM_CD), ARM = zl_text(data$PLANNED_ARM),
    ACTARMCD = zl_upper(data$ACTUAL_ARM_CD), ACTARM = zl_text(data$ACTUAL_ARM), RFICDTC = zl_text(data$CONSENT_DATE),
    RFSTDTC = zl_text(data$FIRST_DOSE_DATE), RFENDTC = zl_text(data$LAST_VISIT_DATE),
    DTHDTC = zl_text(data$DEATH_DATE), DTHFL = dthfl, stringsAsFactors = FALSE
  )
}

#' @zeal sdtm_validate_dm zl_core
sdtm_validate_dm <- function(data) {
  zl_need(data, c("STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SITEID", "SEX", "RACE", "ARMCD", "ARM"), "DM")
  if (any(duplicated(data[c("STUDYID", "USUBJID")]))) zl_stop("DM has more than one record per STUDYID + USUBJID")
  p <- character(0)
  if (any(data$DOMAIN != "DM", na.rm = TRUE) || anyNA(data$DOMAIN)) p <- c(p, "DOMAIN must be 'DM'")
  zl_check(c(p, zl_ct_problems(data, ZL_SDTM$DM$ct)))
  data
}

#' @zeal sdtm_ae_from_raw zl_dates zl_terms
ZL_AE_CRITERIA <- c(AESCONG = "SAE_CONGENITAL_ANOMALY", AESDISAB = "SAE_DISABILITY", AESHOSP = "SAE_HOSPITALIZATION",
                    AESLIFE = "SAE_LIFE_THREATENING", AESMIE = "SAE_MEDICALLY_IMPORTANT")
sdtm_ae_from_raw <- function(data, dm) {
  zl_need(data, ZL_RAW_REQUIRED$RAW_AE, "RAW_AE")
  zl_need(dm, c("USUBJID", "SITEID", "SUBJID"), "DM")
  n <- nrow(data)
  lk <- zl_link(data, dm)
  aesdth <- zl_yn(data$FATAL_FLAG)
  aeser <- zl_yn(data$SERIOUS_FLAG)
  aeser[aesdth == "Y" & aeser != "Y"] <- "Y"
  has_crit <- any(ZL_AE_CRITERIA %in% names(data))
  crit <- lapply(ZL_AE_CRITERIA, function(col) if (has_crit) zl_yn(zl_col(data, col)) else rep(NA_character_, n))
  bodsys <- zl_upper(data$BODY_SYSTEM)
  st <- zl_text(data$START_DATE); en <- zl_text(data$END_DATE)
  out <- data.frame(
    STUDYID = zl_upper(data$STUDY_ID), DOMAIN = rep("AE", n), USUBJID = lk$usubjid, AESEQ = rep(NA_integer_, n),
    AETERM = zl_text(data$VERBATIM_TERM), AELLT = zl_text(zl_col(data, "LOWEST_LEVEL_TERM")),
    AEDECOD = zl_upper(data$PREFERRED_TERM), AEHLT = zl_text(zl_col(data, "HIGH_LEVEL_TERM")),
    AEHLGT = zl_text(zl_col(data, "HIGH_LEVEL_GROUP_TERM")), AEBODSYS = bodsys, AESOC = bodsys,
    AESEV = unname(zl_sev(data$SEVERITY)), AESER = aeser, AEREL = zl_yn(data$RELATED_FLAG),
    AEACN = zl_upper(data$ACTION_TAKEN), AEOUT = zl_upper(data$OUTCOME),
    AESCONG = crit$AESCONG, AESDISAB = crit$AESDISAB, AESDTH = aesdth, AESHOSP = crit$AESHOSP,
    AESLIFE = crit$AESLIFE, AESMIE = crit$AESMIE, AETOXGR = zl_text(data$TOX_GRADE),
    AESTDTC = st, AEENDTC = en, AESTDY = rep(NA_integer_, n), AEENDY = rep(NA_integer_, n),
    stringsAsFactors = FALSE
  )
  if (length(lk$unmatched)) zl_note(length(lk$unmatched), " subject(s) in RAW_AE not found in DM")
  # SDTM record order; AESEQ and AESTDY / AEENDY come from the sdtm_derive_seq / sdtm_derive_dy steps
  out <- out[zl_order(out[c("STUDYID", "USUBJID", "AESTDTC", "AEDECOD")]), , drop = FALSE]
  rownames(out) <- NULL
  out
}

#' @zeal sdtm_validate_ae zl_dates zl_terms
sdtm_validate_ae <- function(data) {
  zl_need(data, c("STUDYID", "DOMAIN", "USUBJID", "AETERM", "AEDECOD", "AEBODSYS", "AESEV", "AESER", "AESTDTC"), "AE")
  p <- character(0)
  if (any(data$DOMAIN != "AE" | is.na(data$DOMAIN))) p <- c(p, "DOMAIN must be 'AE'")
  p <- c(p, zl_missing_problems(data, c("STUDYID", "USUBJID", "AETERM", "AEDECOD")))
  p <- c(p, zl_ct_problems(data, ZL_SDTM$AE$ct))
  if ("AESEQ" %in% names(data)) {
    if (any(zl_missing(data$AESEQ))) p <- c(p, "AESEQ is missing (add the Sequence numbers step, sdtm_derive_seq)")
    else p <- c(p, zl_dup_problem(data, ZL_SDTM$AE$keys, "AE"))
  }
  p <- c(p, zl_iso_problems(data, c("AESTDTC", "AEENDTC")))
  if ("AEENDTC" %in% names(data)) {
    rev <- sum(zl_on_or_before(data$AESTDTC, data$AEENDTC) %in% FALSE)
    if (rev) p <- c(p, paste0("AEENDTC is before AESTDTC for ", rev, " record(s)"))
  }
  crit <- c(names(ZL_AE_CRITERIA), "AESDTH")
  if (all(crit %in% names(data)) && any(!zl_missing(unlist(data[names(ZL_AE_CRITERIA)])))) {
    any_y <- Reduce(`|`, lapply(crit, function(c) !is.na(data[[c]]) & data[[c]] == "Y"))
    no_crit <- sum(data$AESER %in% "Y" & !any_y)
    yes_crit <- sum(data$AESER %in% "N" & any_y)
    if (no_crit) p <- c(p, paste0(no_crit, " serious AE(s) (AESER=Y) have no serious criterion set to Y"))
    if (yes_crit) p <- c(p, paste0(yes_crit, " non-serious AE(s) (AESER=N) have a serious criterion set to Y"))
  }
  zl_check(p)
  data
}

#' @zeal sdtm_ex_from_raw zl_dates zl_terms
sdtm_ex_from_raw <- function(data, dm) {
  zl_need(data, ZL_RAW_REQUIRED$RAW_EX, "RAW_EX")
  zl_need(dm, c("STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC"), "DM")
  n <- nrow(data)
  lk <- zl_link(data, dm)
  dose <- zl_num(data$DOSE, "DOSE", lk$usubjid)
  st <- zl_iso(data$START_DATE); en <- zl_iso(data$END_DATE)
  out <- data.frame(
    STUDYID = lk$studyid, DOMAIN = rep("EX", n), USUBJID = lk$usubjid, EXSEQ = rep(NA_integer_, n),
    EXTRT = zl_upper(data$TREATMENT), EXDOSE = dose, EXDOSU = unname(zl_unit(data$DOSE_UNIT)),
    EXDOSFRM = zl_upper(data$DOSE_FORM), EXROUTE = zl_upper(data$ROUTE), EXSTDTC = st, EXENDTC = en,
    EPOCH = rep("TREATMENT", n), EXSTDY = rep(NA_integer_, n), EXENDY = rep(NA_integer_, n),
    stringsAsFactors = FALSE
  )
  # SDTM record order; EXSEQ and EXSTDY / EXENDY come from the sdtm_derive_seq / sdtm_derive_dy steps
  out <- out[zl_order(out[c("STUDYID", "USUBJID", "EXSTDTC", "EXTRT", "EXENDTC")]), , drop = FALSE]
  rownames(out) <- NULL
  out
}

#' @zeal sdtm_validate_ex zl_dates
sdtm_validate_ex <- function(data) {
  sp <- ZL_SDTM$EX
  zl_need(data, sp$vars, "EX")
  p <- character(0)
  if (any(data$DOMAIN != "EX" | is.na(data$DOMAIN))) p <- c(p, "DOMAIN must be 'EX'")
  p <- c(p, zl_missing_problems(data, c("STUDYID", "USUBJID", "EXTRT", "EXSTDTC")))
  if (any(zl_missing(data$EXSEQ))) p <- c(p, "EXSEQ is missing (add the Sequence numbers step, sdtm_derive_seq)")
  else p <- c(p, zl_dup_problem(data, sp$keys, "EX"))
  dose <- zl_num_or_na(data$EXDOSE)
  if (any((!zl_missing(data$EXDOSE) & is.na(dose)) | (!is.na(dose) & dose < 0))) p <- c(p, "EXDOSE must be a non-negative number")
  if (any(!zl_missing(data$EXDOSE) & zl_missing(data$EXDOSU))) p <- c(p, "EXDOSU is missing for records with an EXDOSE")
  p <- c(p, zl_iso_problems(data, c("EXSTDTC", "EXENDTC")))
  if (any(zl_on_or_before(data$EXSTDTC, data$EXENDTC) %in% FALSE)) p <- c(p, "EXENDTC is before EXSTDTC")
  zl_check(c(p, zl_ct_problems(data, sp$ct)))
  data
}

#' @zeal sdtm_derive_seq zl_core
# --SEQ: 1..n within STUDYID / USUBJID by the sort keys (missing last, ties in record order)
sdtm_derive_seq <- function(data, seq = "AESEQ", by = c("AESTDTC", "AEDECOD")) {
  if (!grepl("^[A-Z]{2}SEQ$", seq)) zl_stop(seq, " is not a sequence variable (--SEQ, e.g. AESEQ)")
  miss <- setdiff(by, names(data))
  if (length(miss)) zl_stop("no column ", paste(miss, collapse = ", "), " to sort by")
  grp <- paste(data$STUDYID, data$USUBJID, sep = "\r")
  o <- zl_order(c(list(grp), lapply(by, function(c) data[[c]]), list(seq_len(nrow(data)))))
  n <- integer(nrow(data))
  n[o] <- zl_seq_within(grp[o])
  data[[seq]] <- n
  data
}

#' @zeal sdtm_derive_dy zl_dates
# --DY of each --DTC against DM.RFSTDTC: no day 0, complete dates only
sdtm_derive_dy <- function(data, dm, dy = c("AESTDY", "AEENDY")) {
  bad <- dy[!grepl("^[A-Z]{2}(ST|EN)?DY$", dy)]
  if (length(bad)) zl_stop(bad[1], " is not a study-day variable (--DY, --STDY or --ENDY)")
  dtc <- sub("DY$", "DTC", dy)
  miss <- setdiff(dtc, names(data))
  if (length(miss)) zl_stop("no column ", paste(miss, collapse = ", "), " to take the study day from")
  if (anyDuplicated(dm$USUBJID)) zl_stop("DM has more than one record for ", dm$USUBJID[anyDuplicated(dm$USUBJID)])
  i <- match(data$USUBJID, dm$USUBJID)
  if (any(is.na(i))) zl_note(length(unique(data$USUBJID[is.na(i)])), " subject(s) not in DM get no study day")
  ref <- dm$RFSTDTC[i]
  for (k in seq_along(dy)) data[[dy[k]]] <- zl_study_day(data[[dtc[k]]], ref)
  data
}

#' @zeal zl_findings zl_dates
ZL_CENSORED <- "^\\s*(<=|>=|<|>)\\s*([-+]?[0-9]+(\\.[0-9]+)?)\\s*$"
# one result -> c(stresc, stresn, stresu, converted) following zeal_sdtm.sdtm_domains.standardize_result
zl_standardize <- function(orres, testcd, unit, conversions, result_codes) {
  n <- length(orres)
  stresc <- rep(NA_character_, n); stresn <- rep(NA_real_, n); stresu <- rep(NA_character_, n); conv_ok <- rep(TRUE, n)
  for (i in which(!is.na(orres))) {
    key <- paste(testcd[i], unit[i], sep = "|")
    num <- zl_num_or_na(orres[i])
    cv <- if (!is.na(unit[i])) conversions[[key]] else NULL
    if (!is.null(cv)) {
      if (!is.na(num)) {
        v <- zl_round((num + cv$offset) * cv$factor, cv$decimals)
        stresc[i] <- zl_fmt_num(v); stresn[i] <- v; stresu[i] <- cv$unit
      } else if (grepl(ZL_CENSORED, orres[i], perl = TRUE)) {
        m <- regmatches(orres[i], regexec(ZL_CENSORED, orres[i], perl = TRUE))[[1]]
        v <- zl_round((as.numeric(m[3]) + cv$offset) * cv$factor, cv$decimals)
        stresc[i] <- paste0(m[2], zl_fmt_num(v)); stresu[i] <- cv$unit
      } else {
        stresc[i] <- toupper(orres[i])
      }
      next
    }
    codes <- result_codes[[if (!is.na(testcd[i]) && testcd[i] %in% names(result_codes)) testcd[i] else "*"]]
    up <- toupper(orres[i])
    if (!is.null(codes) && up %in% names(codes)) {
      std <- codes[[up]]
      if (is.numeric(std)) { stresc[i] <- zl_fmt_num(std); stresn[i] <- std } else stresc[i] <- std
    } else if (!is.na(unit[i])) {
      stresc[i] <- orres[i]; conv_ok[i] <- FALSE
    } else if (!is.na(num)) {
      stresc[i] <- zl_fmt_num(num); stresn[i] <- num
    } else {
      stresc[i] <- up
    }
  }
  list(stresc = stresc, stresn = stresn, stresu = stresu, converted = conv_ok)
}
# last non-missing result on or before RFSTDTC per group -> "Y"
zl_baseline <- function(dtc, rfst, status, stresc, visitnum, group) {
  n <- length(dtc)
  ok <- !(status %in% "NOT DONE") & !zl_missing(stresc) & (zl_on_or_before(dtc, rfst) %in% TRUE)
  flag <- rep(NA_character_, n)
  if (!any(ok)) return(flag)
  idx <- which(ok)
  dtm <- zl_parts(dtc)$dtm[idx]
  vis <- ifelse(is.na(visitnum[idx]), -1, visitnum[idx])
  o <- idx[order(group[idx], dtm, vis, idx, method = "radix")]
  last <- !duplicated(group[o], fromLast = TRUE)
  flag[o[last]] <- "Y"
  flag
}

#' @zeal sdtm_lb_from_raw zl_findings zl_terms
ZL_LB_TESTS <- list(ALT = c("Alanine Aminotransferase", "CHEMISTRY"), CREAT = c("Creatinine", "CHEMISTRY"),
                    HGB = c("Hemoglobin", "HEMATOLOGY"))
ZL_LB_CONV <- list(
  "ALT|U/L" = list(unit = "U/L", factor = 1, decimals = 0, offset = 0),
  "CREAT|mg/dL" = list(unit = "umol/L", factor = 88.42, decimals = 1, offset = 0),
  "CREAT|umol/L" = list(unit = "umol/L", factor = 1, decimals = 1, offset = 0),
  "HGB|g/dL" = list(unit = "g/L", factor = 10, decimals = 0, offset = 0),
  "HGB|g/L" = list(unit = "g/L", factor = 1, decimals = 0, offset = 0)
)
sdtm_lb_from_raw <- function(data, dm) {
  zl_need(data, ZL_RAW_REQUIRED$RAW_LB, "RAW_LB")
  zl_need(dm, c("STUDYID", "USUBJID", "SITEID", "SUBJID", "RFSTDTC"), "DM")
  n <- nrow(data)
  lk <- zl_link(data, dm)
  rfst <- dm$RFSTDTC[lk$i]
  testcd <- zl_upper(data$TEST_CODE)
  visitnum <- zl_num(data$VISIT_NUM, "VISIT_NUM", lk$usubjid)
  nd <- zl_yn(data$NOT_DONE) == "Y"
  orres <- zl_text(data$RESULT)
  cleared <- nd & is.na(orres)
  orresu <- ifelse(cleared, NA, zl_unit(data$RESULT_UNIT))
  lo <- ifelse(cleared, NA, zl_text(data$REF_LOW)); hi <- ifelse(cleared, NA, zl_text(data$REF_HIGH))
  # LB converts only when the (TESTCD, unit) pair is known; otherwise the character result is kept as is
  std <- list(stresc = orres, stresn = rep(NA_real_, n), stresu = rep(NA_character_, n))
  stlo <- rep(NA_real_, n); sthi <- rep(NA_real_, n)
  noconv <- character(0)
  for (i in which(!is.na(orres))) {
    cv <- ZL_LB_CONV[[paste(testcd[i], orresu[i], sep = "|")]]
    if (is.null(cv)) { noconv <- c(noconv, paste(testcd[i], "in", orresu[i])); next }
    s1 <- zl_standardize(orres[i], testcd[i], orresu[i], ZL_LB_CONV, list())
    std$stresc[i] <- if (is.na(zl_num_or_na(orres[i])) && !grepl(ZL_CENSORED, orres[i], perl = TRUE)) orres[i] else s1$stresc
    std$stresn[i] <- s1$stresn; std$stresu[i] <- cv$unit
    stlo[i] <- zl_round(zl_num_or_na(lo[i]) * cv$factor, cv$decimals)
    sthi[i] <- zl_round(zl_num_or_na(hi[i]) * cv$factor, cv$decimals)
  }
  if (length(noconv)) zl_note("no standard-unit conversion for ", paste(unique(noconv), collapse = ", "))
  nrind <- ifelse(is.na(std$stresn) | (is.na(stlo) & is.na(sthi)), NA,
                  ifelse(!is.na(stlo) & std$stresn < stlo, "LOW", ifelse(!is.na(sthi) & std$stresn > sthi, "HIGH", "NORMAL")))
  lbtest <- zl_text(data$TEST_NAME); lbcat <- zl_upper(data$CATEGORY)
  dflt <- function(k) vapply(testcd, function(t) if (!is.na(t) && t %in% names(ZL_LB_TESTS)) ZL_LB_TESTS[[t]][k] else NA_character_, "")
  lbtest <- ifelse(is.na(lbtest), dflt(1), lbtest); lbcat <- ifelse(is.na(lbcat), dflt(2), lbcat)
  lbdtc <- zl_iso(data$COLLECTION_DATE)
  out <- data.frame(
    STUDYID = lk$studyid, DOMAIN = rep("LB", n), USUBJID = lk$usubjid, LBSEQ = rep(NA_integer_, n),
    LBTESTCD = testcd, LBTEST = unname(lbtest), LBCAT = unname(lbcat), LBORRES = orres, LBORRESU = unname(orresu),
    LBORNRLO = lo, LBORNRHI = hi, LBSTRESC = std$stresc, LBSTRESN = std$stresn, LBSTRESU = std$stresu,
    LBSTNRLO = stlo, LBSTNRHI = sthi, LBNRIND = nrind, LBSTAT = ifelse(nd, "NOT DONE", NA),
    LBREASND = ifelse(nd, zl_text(data$REASON_NOT_DONE), NA), LBBLFL = rep(NA_character_, n),
    VISITNUM = visitnum, VISIT = zl_upper(data$VISIT_NAME), LBDTC = lbdtc, LBDY = rep(NA_integer_, n),
    stringsAsFactors = FALSE
  )
  o <- zl_order(out[c("STUDYID", "USUBJID", "LBCAT", "LBTESTCD", "VISITNUM", "LBDTC")])
  out <- out[o, , drop = FALSE]; rfst <- rfst[o]
  out$LBBLFL <- zl_baseline(out$LBDTC, rfst, out$LBSTAT, out$LBSTRESC, out$VISITNUM,
                            paste(out$STUDYID, out$USUBJID, out$LBTESTCD, sep = "\r"))
  rownames(out) <- NULL
  out
}

#' @zeal sdtm_validate_lb zl_dates
sdtm_validate_lb <- function(data) {
  sp <- ZL_SDTM$LB
  zl_need(data, sp$vars, "LB")
  p <- character(0)
  if (any(data$DOMAIN != "LB" | is.na(data$DOMAIN))) p <- c(p, "DOMAIN must be 'LB'")
  p <- c(p, zl_missing_problems(data, c("STUDYID", "USUBJID", "LBTESTCD", "LBTEST")))
  if (any(zl_missing(data$LBSEQ))) p <- c(p, "LBSEQ is missing (add the Sequence numbers step, sdtm_derive_seq)")
  else p <- c(p, zl_dup_problem(data, sp$keys, "LB"))
  nd <- !zl_missing(data$LBSTAT)
  if (any(nd & !zl_missing(data$LBORRES))) p <- c(p, "LBORRES is filled for records with LBSTAT NOT DONE")
  if (any(!nd & zl_missing(data$LBORRES))) p <- c(p, "LBORRES is missing for records without LBSTAT NOT DONE")
  num <- zl_num_or_na(data$LBSTRESN)
  if (any(!zl_missing(data$LBSTRESN) & is.na(num))) p <- c(p, "LBSTRESN must be numeric")
  if (any(!is.na(num) & zl_missing(data$LBSTRESU))) p <- c(p, "LBSTRESU is missing for records with a numeric LBSTRESN")
  bl <- data$LBBLFL %in% "Y"
  if (any(duplicated(paste(data$USUBJID, data$LBTESTCD)[bl]))) p <- c(p, "LBBLFL is Y more than once for a subject/test")
  p <- c(p, zl_iso_problems(data, "LBDTC"))
  zl_check(c(p, zl_ct_problems(data, sp$ct)))
  data
}

#' @zeal sdtm_suppdm_from_raw zl_core
ZL_SUPPDM_SOURCES <- c(STRATUM_1 = "STRATA1", STRATUM_2 = "STRATA2", BMK1 = "BMRKR1", BMK2 = "BMRKR2")
sdtm_suppdm_from_raw <- function(data, dm, biomarkers = NULL) {
  zl_need(data, ZL_RAW_REQUIRED$RAW_RAND, "RAW_RAND")
  if (!is.null(biomarkers)) zl_need(biomarkers, ZL_RAW_REQUIRED$RAW_BIOMARKER, "RAW_BIOMARKER")
  zl_need(dm, c("STUDYID", "USUBJID", "SITEID", "SUBJID"), "DM")
  meta <- ZL_SDTM$SUPPDM$qnams
  rec <- function(lk, qnam, value) {
    val <- zl_text(value)
    keep <- !is.na(val)
    if (!is.null(meta[[qnam]]) && identical(meta[[qnam]]$type, "text")) val <- toupper(val)
    data.frame(STUDYID = lk$studyid[keep], RDOMAIN = rep("DM", sum(keep)), USUBJID = lk$usubjid[keep],
               IDVAR = rep(NA_character_, sum(keep)), IDVARVAL = rep(NA_character_, sum(keep)),
               QNAM = rep(qnam, sum(keep)), QLABEL = rep(if (is.null(meta[[qnam]])) NA else meta[[qnam]]$label, sum(keep)),
               QVAL = val[keep], QORIG = rep(if (is.null(meta[[qnam]])) NA else meta[[qnam]]$origin, sum(keep)),
               stringsAsFactors = FALSE)
  }
  lk <- zl_link(data, dm)
  parts <- list(rec(lk, "STRATA1", data$STRATUM_1), rec(lk, "STRATA2", data$STRATUM_2))
  if (!is.null(biomarkers) && nrow(biomarkers)) {
    lb <- zl_link(biomarkers, dm)
    marker <- zl_upper(biomarkers$MARKER)
    for (m in intersect(c("BMK1", "BMK2"), unique(marker))) {
      sel <- !is.na(marker) & marker == m
      parts[[length(parts) + 1]] <- rec(lapply(lb[c("studyid", "usubjid")], `[`, sel), ZL_SUPPDM_SOURCES[[m]], biomarkers$RESULT[sel])
    }
    unknown <- setdiff(unique(marker), names(ZL_SUPPDM_SOURCES))
    if (length(unknown)) zl_note("biomarker(s) without a SUPPDM QNAM: ", paste(unknown, collapse = ", "))
  }
  out <- do.call(rbind, parts)
  out <- out[zl_order(out[c("STUDYID", "USUBJID", "QNAM")]), , drop = FALSE]
  rownames(out) <- NULL
  out
}

#' @zeal sdtm_validate_suppdm zl_core
sdtm_validate_suppdm <- function(data) {
  sp <- ZL_SDTM$SUPPDM
  zl_need(data, sp$vars, "SUPPDM")
  p <- zl_missing_problems(data, c("STUDYID", "USUBJID", "QNAM", "QLABEL", "QVAL"))
  p <- c(p, zl_dup_problem(data, sp$keys, "SUPPDM"))
  bad <- !zl_missing(data$QNAM) & !grepl("^[A-Z][A-Z0-9_]{0,7}$", data$QNAM)
  if (any(bad)) p <- c(p, "QNAM must be at most 8 characters, upper case, starting with a letter")
  for (q in names(sp$qnams)) {
    m <- sp$qnams[[q]]
    sel <- data$QNAM %in% q
    if (!any(sel)) next
    if (any(data$QLABEL[sel] != m$label | is.na(data$QLABEL[sel]))) p <- c(p, paste0("QLABEL of ", q, " must be '", m$label, "'"))
    if (!is.null(m$origin) && any(data$QORIG[sel] != m$origin | is.na(data$QORIG[sel]))) p <- c(p, paste0("QORIG of ", q, " must be '", m$origin, "'"))
    if (identical(m$type, "float") && any(is.na(zl_num_or_na(data$QVAL[sel])))) p <- c(p, paste0(q, " QVAL is not a number"))
    if (!is.null(m$values) && any(!data$QVAL[sel] %in% m$values)) p <- c(p, paste0(q, " QVAL outside its value list"))
  }
  zl_check(c(p, zl_ct_problems(data, sp$ct)))
  data
}

#' @zeal zl_domain_engine zl_findings zl_terms
# the declarative engine of zeal_sdtm.sdtm_domains: map_domain() and validate_domain()
zl_convert <- function(f, data, who) {
  raw <- if (!is.null(f$raw)) data[[f$raw]] else NULL
  switch(f$kind,
    const = rep(f$value, nrow(data)),
    text = zl_text(raw),
    upper = zl_upper(raw),
    yn = zl_yn(raw, allow_blank = TRUE),
    iso = zl_iso(raw),
    sev = unname(zl_sev(raw)),
    unit = unname(zl_unit(raw, ZL_UNITS_ALL)),
    num = zl_num(raw, f$raw, who),
    code = {
      key <- zl_upper(raw)
      hit <- !is.na(key) & key %in% names(f$codes)
      out <- key
      out[hit] <- unname(unlist(f$codes[key[hit]]))
      if (any(!is.na(key) & !hit)) zl_note(f$var, " value(s) not in the mapping code list (kept upper case): ",
                                           paste(unique(key[!is.na(key) & !hit]), collapse = ", "))
      out
    },
    zl_stop("unknown field kind ", f$kind)
  )
}
zl_epoch <- function(dtc, rfst, rfen) {
  a <- zl_parts(dtc)$ok
  day <- zl_study_day(dtc, rfst)
  out <- rep(NA_character_, length(a))
  scr <- a & (!zl_parts(rfst)$ok | (!is.na(day) & day < 1))
  out[a] <- "TREATMENT"
  out[scr] <- "SCREENING"
  fu <- a & !scr & zl_parts(rfen)$ok & (zl_on_or_before(dtc, rfen) %in% FALSE)
  out[fu] <- "FOLLOW-UP"
  out
}
zl_map_domain <- function(sp, data, dm) {
  zl_need(data, sp$raw_required, sp$raw_name)
  zl_need(dm, sp$dm_reads, "DM")
  n <- nrow(data)
  p <- sp$domain
  lk <- zl_link(data, dm)
  rec <- zl_frame(n, sp$variables)
  rec$STUDYID <- lk$studyid; rec$DOMAIN <- rep(p, n); rec$USUBJID <- lk$usubjid
  for (f in sp$fields) rec[[f$var]] <- zl_convert(f, data, lk$usubjid)
  dmx <- dm[lk$i, , drop = FALSE]
  fi <- sp$findings
  if (!is.null(fi)) {
    nd <- if (!is.null(fi$not_done)) zl_yn(data[[fi$not_done]]) == "Y" else rep(FALSE, n)
    if (any(nd)) {
      rec[[paste0(p, "STAT")]][nd] <- "NOT DONE"
      if (!is.null(fi$reason)) rec[[paste0(p, "REASND")]][nd] <- zl_text(data[[fi$reason]])[nd]
      u <- paste0(p, "ORRESU")
      if (u %in% names(rec)) rec[[u]][nd & is.na(rec[[paste0(p, "ORRES")]])] <- NA
    }
    unit <- if (paste0(p, "ORRESU") %in% names(rec)) rec[[paste0(p, "ORRESU")]] else rep(NA_character_, n)
    st <- zl_standardize(rec[[paste0(p, "ORRES")]], rec[[paste0(p, "TESTCD")]], unit, fi$conversions, fi$result_codes)
    has <- !is.na(rec[[paste0(p, "ORRES")]])
    rec[[paste0(p, "STRESC")]][has] <- st$stresc[has]
    if (paste0(p, "STRESN") %in% names(rec)) rec[[paste0(p, "STRESN")]] <- ifelse(has, st$stresn, NA_real_)
    if (paste0(p, "STRESU") %in% names(rec)) rec[[paste0(p, "STRESU")]][has] <- st$stresu[has]
    if (any(!st$converted)) zl_note(p, ": result(s) without a standard-unit conversion")
  }
  if (!is.null(sp$row_hook)) {
    rec <- get(sp$row_hook)(rec, data, dmx)
    if (".drop" %in% names(rec)) {
      keep <- !rec$.drop
      rec <- rec[keep, setdiff(names(rec), ".drop"), drop = FALSE]
      dmx <- dmx[keep, , drop = FALSE]
    }
  }
  if (!is.null(sp$table_hook)) {
    res <- get(sp$table_hook)(rec, dmx)
    rec <- res$rec; dmx <- res$dm
  }
  rfst <- zl_col(dmx, "RFSTDTC")
  if (!is.null(sp$epoch_from)) {
    need <- is.na(rec$EPOCH)
    rec$EPOCH[need] <- zl_epoch(rec[[sp$epoch_from]], rfst, zl_col(dmx, "RFENDTC"))[need]
  }
  for (sd in sp$study_days) rec[[sd[2]]] <- zl_study_day(rec[[sd[1]]], rfst)
  keys <- list(rec$STUDYID, rec$USUBJID)
  for (v in sp$sort) {
    x <- rec[[v]]
    if (!is.null(sp$rank[[v]])) { r <- match(x, sp$rank[[v]]); x <- ifelse(is.na(r), length(sp$rank[[v]]) + 1L, r) }
    keys[[length(keys) + 1]] <- x
  }
  o <- zl_order(keys)
  rec <- rec[o, , drop = FALSE]; rfst <- rfst[o]
  seq_var <- paste0(p, "SEQ")
  if (seq_var %in% names(rec)) rec[[seq_var]] <- zl_seq_within(paste(rec$STUDYID, rec$USUBJID, sep = "\r"))
  if (!is.null(fi) && isTRUE(fi$baseline) && paste0(p, "BLFL") %in% names(rec)) {
    grp <- do.call(paste, c(list(rec$STUDYID, rec$USUBJID, rec[[paste0(p, "TESTCD")]]),
                            lapply(fi$baseline_by, function(v) rec[[v]]), sep = "\r"))
    rec[[paste0(p, "BLFL")]] <- zl_baseline(rec[[paste0(p, "DTC")]], rfst, zl_col(rec, paste0(p, "STAT")),
                                           rec[[paste0(p, "STRESC")]], zl_col(rec, "VISITNUM"), grp)
  }
  if (length(lk$unmatched)) zl_note(p, ": ", length(lk$unmatched), " subject(s) in ", sp$raw_name, " not found in DM")
  rownames(rec) <- NULL
  rec
}
zl_validate_domain <- function(sp, data) {
  p <- sp$domain
  zl_need(data, sp$spec_vars, p)
  pr <- character(0)
  if (any(data$DOMAIN != p | is.na(data$DOMAIN))) pr <- c(pr, paste0("DOMAIN must be '", p, "'"))
  pr <- c(pr, zl_missing_problems(data, intersect(sp$required, names(data))))
  pr <- c(pr, zl_dup_problem(data, sp$keys, p))
  seq_var <- paste0(p, "SEQ")
  if (seq_var %in% names(data)) {
    s <- zl_num_or_na(data[[seq_var]])
    if (any(!zl_missing(data[[seq_var]]) & (is.na(s) | s != trunc(s)))) pr <- c(pr, paste0(seq_var, " must be a whole number"))
  }
  tcd <- paste0(p, "TESTCD")
  if (tcd %in% names(data) && any(!zl_missing(data[[tcd]]) & !grepl("^[A-Z][A-Z0-9_]{0,7}$", data[[tcd]])))
    pr <- c(pr, paste0(tcd, " must be at most 8 characters, upper case, starting with a letter"))
  pr <- c(pr, zl_iso_problems(data, grep("DTC$", names(data), value = TRUE)))
  st <- paste0(p, "STDTC"); en <- paste0(p, "ENDTC")
  if (all(c(st, en) %in% names(data)) && any(zl_on_or_before(data[[st]], data[[en]]) %in% FALSE))
    pr <- c(pr, paste0(en, " is before ", st))
  enr <- paste0(p, "ENRTPT")
  if (all(c(enr, en) %in% names(data)) && any(data[[enr]] %in% "ONGOING" & !zl_missing(data[[en]])))
    pr <- c(pr, paste0("records are ONGOING (", enr, ") but have an ", en))
  dose <- paste0(p, "DOSE")
  if (dose %in% names(data)) {
    v <- zl_num_or_na(data[[dose]])
    if (any((!zl_missing(data[[dose]]) & is.na(v)) | (!is.na(v) & v < 0))) pr <- c(pr, paste0(dose, " must be a non-negative number"))
    dosu <- paste0(p, "DOSU")
    if (dosu %in% names(data) && any(!zl_missing(data[[dose]]) & zl_missing(data[[dosu]]))) pr <- c(pr, paste0(dosu, " is missing for records with a ", dose))
  }
  if (!is.null(sp$findings)) {
    o <- paste0(p, "ORRES"); s <- paste0(p, "STAT")
    if (all(c(o, s) %in% names(data))) {
      if (any(!zl_missing(data[[s]]) & !zl_missing(data[[o]]))) pr <- c(pr, paste0(o, " is filled for records with ", s, " NOT DONE"))
      if (any(zl_missing(data[[s]]) & zl_missing(data[[o]]))) pr <- c(pr, paste0(o, " is missing for records without ", s, " NOT DONE"))
    }
    sn <- paste0(p, "STRESN"); su <- paste0(p, "STRESU")
    if (sn %in% names(data)) {
      v <- zl_num_or_na(data[[sn]])
      if (any(!zl_missing(data[[sn]]) & is.na(v))) pr <- c(pr, paste0(sn, " must be numeric"))
      if (su %in% names(data) && any(!is.na(v) & zl_missing(data[[su]]))) pr <- c(pr, paste0(su, " is missing for records with a numeric ", sn))
    }
    bl <- paste0(p, "BLFL")
    if (bl %in% names(data)) {
      grp <- do.call(paste, c(list(data$USUBJID, data[[tcd]]), lapply(sp$findings$baseline_by, function(v) data[[v]]), sep = "\r"))
      if (any(duplicated(grp[data[[bl]] %in% "Y"]))) pr <- c(pr, paste0(bl, " is Y more than once for a subject/test"))
    }
  }
  pr <- c(pr, zl_ct_problems(data, sp$ct))
  if (!is.null(sp$checks)) pr <- c(pr, get(sp$checks)(data))
  zl_check(pr)
  data
}

#' @zeal zl_hook_ds zl_core
zl_hook_ds <- function(rec, data, dm) {
  term <- toupper(ifelse(is.na(rec$DSTERM), "", rec$DSTERM))
  decod <- ifelse(term %in% names(ZL_DS_DECODE), ZL_DS_DECODE[term], NA)
  decod[is.na(decod) & startsWith(term, "DEATH DUE TO")] <- "DEATH"
  decod[is.na(decod) & startsWith(term, "SCREEN FAILURE")] <- "SCREEN FAILURE"
  unk <- is.na(decod) & term != ""
  if (any(unk)) zl_note("DS: DSTERM value(s) without a standard DSDECOD (kept upper case): ", paste(unique(term[unk]), collapse = ", "))
  decod[unk] <- term[unk]
  rec$DSDECOD <- unname(decod)
  rfst <- zl_col(dm, "RFSTDTC")
  rec$EPOCH <- ifelse(rec$DSCAT %in% "PROTOCOL MILESTONE" | rec$DSDECOD %in% "SCREEN FAILURE" | zl_missing(rfst), "SCREENING",
                      ifelse(rec$DSSCAT %in% "STUDY TREATMENT", "TREATMENT", "FOLLOW-UP"))
  rec
}
zl_check_ds <- function(data) {
  out <- character(0)
  disp <- data$DSCAT %in% "DISPOSITION EVENT"
  if (any(disp & zl_missing(data$DSSCAT))) out <- c(out, "DSSCAT is missing for DISPOSITION EVENT record(s)")
  key <- c(paste(data$USUBJID, data$DSSCAT)[disp & !zl_missing(data$DSSCAT)], paste(data$USUBJID, "RANDOMIZED")[data$DSDECOD %in% "RANDOMIZED"])
  if (any(duplicated(key))) out <- c(out, "subject(s) have more than one disposition or RANDOMIZED record")
  out
}

#' @zeal zl_hook_mh zl_dates
zl_hook_mh <- function(rec, data, dm) {
  ongoing <- zl_yn(data$ONGOING, allow_blank = TRUE) %in% "Y"
  rec$MHENRTPT <- ifelse(ongoing, "ONGOING", NA)
  rec$MHENTPT <- ifelse(ongoing, "SCREENING", NA)
  late <- zl_on_or_before(zl_col(dm, "RFSTDTC"), rec$MHSTDTC) %in% TRUE
  if (any(late)) zl_note("MH: medical history record(s) starting on or after RFSTDTC (should they be AEs?)")
  rec
}

#' @zeal zl_hook_ce zl_core
zl_hook_ce <- function(rec, data, dm) {
  rec$CEPRESP <- ifelse(rec$CEPRESP %in% "Y", "Y", NA)
  rec$CEOCCUR[!rec$CEPRESP %in% "Y"] <- NA
  rec
}
zl_check_ce <- function(data) {
  out <- character(0)
  presp <- data$CEPRESP %in% "Y"
  if (any(!presp & !zl_missing(data$CEOCCUR))) out <- c(out, "CEOCCUR is filled for records that are not pre-specified (CEPRESP)")
  if (any(presp & zl_missing(data$CEOCCUR))) out <- c(out, "CEOCCUR is missing for pre-specified record(s)")
  if (any(data$CEOCCUR %in% "N" & (!zl_missing(data$CESEV) | !zl_missing(data$CESTDTC)))) out <- c(out, "records with CEOCCUR N have a severity or start date")
  out
}

#' @zeal zl_hook_cm zl_core
zl_hook_cm <- function(rec, data, dm) {
  ongoing <- zl_yn(data$ONGOING, allow_blank = TRUE) %in% "Y"
  rec$CMENRTPT <- ifelse(ongoing, "ONGOING", NA)
  rec$CMENTPT <- ifelse(ongoing, "END OF STUDY", NA)
  rec
}

#' @zeal zl_check_su zl_core
zl_check_su <- function(data) {
  out <- character(0)
  if (any(data$SUNCF %in% "NEVER" & (!zl_missing(data$SUDOSE) | !zl_missing(data$SUSTDTC)))) out <- c(out, "NEVER record(s) have a dose or start date")
  if (any(data$SUNCF %in% "CURRENT" & !zl_missing(data$SUENDTC))) out <- c(out, "CURRENT record(s) have an end date")
  out
}

#' @zeal zl_hook_pe zl_core
zl_hook_pe <- function(rec, data, dm) {
  nd <- rec$PESTAT %in% "NOT DONE"
  status <- zl_upper(data$RESULT)
  normal <- !nd & status %in% "NORMAL"
  abn <- !nd & status %in% "ABNORMAL"
  other <- !nd & !is.na(status) & !normal & !abn
  rec$PEORRES[nd] <- NA; rec$PESTRESC[nd] <- NA; rec$PECLSIG[nd] <- NA
  rec$PEORRES[normal] <- "NORMAL"; rec$PESTRESC[normal] <- "NORMAL"; rec$PECLSIG[normal] <- NA
  finding <- zl_text(data$FINDING)
  rec$PEORRES[abn] <- ifelse(is.na(finding[abn]), "ABNORMAL", finding[abn])
  rec$PESTRESC[abn] <- "ABNORMAL"
  rec$PECLSIG[abn] <- zl_yn(data$CLIN_SIG, allow_blank = TRUE)[abn]
  rec$PEORRES[other] <- status[other]; rec$PESTRESC[other] <- status[other]
  rec
}
zl_check_pe <- function(data) {
  out <- character(0)
  if (any(data$PESTRESC %in% "ABNORMAL" & zl_missing(data$PECLSIG))) out <- c(out, "PECLSIG is missing for ABNORMAL finding(s)")
  if (any(data$PESTRESC %in% "NORMAL" & !zl_missing(data$PECLSIG))) out <- c(out, "PECLSIG is filled for NORMAL finding(s)")
  out
}

#' @zeal zl_hook_qs zl_core
zl_hook_qs <- function(rec, dm) {
  items <- which(rec$QSCAT %in% "PHQ-9" & rec$QSTESTCD %in% ZL_PHQ9_ITEMS)
  grp <- paste(rec$STUDYID[items], rec$USUBJID[items], rec$VISITNUM[items], sep = "\r")
  add <- list(); add_dm <- integer(0)
  for (g in unique(grp)) {
    idx <- items[grp == g]
    scores <- rec$QSSTRESN[idx]
    if (!setequal(rec$QSTESTCD[idx], ZL_PHQ9_ITEMS) || anyNA(scores)) {
      zl_note("QS: subject visit without a PHQ-9 total (not all nine items scored): ", rec$USUBJID[idx[1]], " visit ", rec$VISITNUM[idx[1]])
      next
    }
    first <- rec[idx[1], , drop = FALSE]
    tot <- first; tot[1, ] <- NA
    total <- sum(scores)
    tot$STUDYID <- first$STUDYID; tot$DOMAIN <- "QS"; tot$USUBJID <- first$USUBJID
    tot$QSTESTCD <- "PHQ9TOT"; tot$QSTEST <- "PHQ9-Total Score"; tot$QSCAT <- "PHQ-9"
    tot$QSORRES <- zl_fmt_num(total); tot$QSSTRESC <- zl_fmt_num(total); tot$QSSTRESN <- total; tot$QSDRVFL <- "Y"
    tot$VISITNUM <- first$VISITNUM; tot$VISIT <- first$VISIT; tot$QSDTC <- first$QSDTC
    add[[length(add) + 1]] <- tot; add_dm <- c(add_dm, idx[1])
  }
  if (length(add)) {
    rec <- rbind(rec, do.call(rbind, add))
    dm <- rbind(dm, dm[add_dm, , drop = FALSE])
  }
  list(rec = rec, dm = dm)
}
zl_check_qs <- function(data) {
  out <- character(0)
  key <- paste(data$USUBJID, data$VISITNUM, sep = "\r")
  tot <- data$QSTESTCD %in% "PHQ9TOT"
  items <- tapply(zl_num_or_na(data$QSSTRESN[!tot]), key[!tot], sum, na.rm = TRUE)
  tv <- zl_num_or_na(data$QSSTRESN[tot])
  iv <- items[key[tot]]
  if (any(is.na(tv) | is.na(iv) | abs(tv - iv) > 1e-9)) out <- c(out, "PHQ-9 total does not equal the sum of its items")
  if (any(tot & !data$QSDRVFL %in% "Y") || any(!tot & data$QSDRVFL %in% "Y")) out <- c(out, "QSDRVFL must be Y exactly on derived totals")
  out
}

#' @zeal zl_hook_sc zl_core
zl_hook_sc <- function(rec, data, dm) {
  hit <- !is.na(rec$SCTESTCD) & rec$SCTESTCD %in% names(ZL_SC_TESTS)
  rec$SCTEST[hit] <- unname(ZL_SC_TESTS[rec$SCTESTCD[hit]])
  if (any(rec$SCTESTCD %in% "CHILDPOT" & zl_col(dm, "SEX") %in% "M")) zl_note("SC: male subject(s) with a childbearing potential record")
  rec
}
zl_check_sc <- function(data) {
  if (any(duplicated(data[c("USUBJID", "SCTESTCD")]))) "SC has more than one record per subject and SCTESTCD" else character(0)
}

#' @zeal zl_hook_ie zl_core
zl_hook_ie <- function(rec, data, dm) {
  exc <- (rec$IECAT %in% "INCLUSION" & rec$IEORRES %in% "N") | (rec$IECAT %in% "EXCLUSION" & rec$IEORRES %in% "Y")
  rec$IESTRESC <- ifelse(exc, rec$IEORRES, NA)
  rec$.drop <- !exc
  rec
}
zl_check_ie <- function(data) {
  ok <- (data$IECAT %in% "INCLUSION" & data$IEORRES %in% "N") | (data$IECAT %in% "EXCLUSION" & data$IEORRES %in% "Y")
  if (any(!ok)) "records are not exceptions (INCLUSION must be N, EXCLUSION must be Y)" else character(0)
}

#' @zeal zl_hook_sv zl_core
zl_hook_sv <- function(rec, data, dm) {
  uns <- zl_yn(data$UNSCHEDULED, allow_blank = TRUE) %in% "Y"
  rec$SVENDTC <- rec$SVSTDTC
  vn <- rec$VISITNUM
  whole <- !is.na(vn) & vn == trunc(vn)
  plan <- unname(ZL_VISIT_PLAN[as.character(vn)])
  rec$VISITDY <- ifelse(uns | !whole, NA, plan)
  rec$SVUPDES <- ifelse(uns, zl_text(data$VISIT_REASON), NA)
  rec
}
zl_check_sv <- function(data) {
  v <- zl_num_or_na(data$VISITNUM)
  if (any(!is.na(v) & v != trunc(v) & zl_missing(data$SVUPDES))) "SVUPDES is missing for unscheduled visit(s)" else character(0)
}

#' @zeal adam_adsl_from_dm zl_tidy
ZL_DM_KEEP <- c("STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGE", "AGEU", "SEX", "RACE", "ETHNIC",
                "COUNTRY", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC", "DTHDTC", "DTHFL")
adam_adsl_from_dm <- function(data, screen_failures = FALSE) {
  zl_need(data, ZL_DM_KEEP, "DM")
  x <- zl_tidy(data, "DM")
  d <- unique(x$USUBJID[duplicated(x$USUBJID)])
  if (length(d)) zl_stop("DM: ", length(d), " subjects have more than one record, e.g. ", d[1])
  if (!isTRUE(screen_failures)) x <- x[!(x$ARMCD %in% "SCRNFAIL"), , drop = FALSE]
  x <- x[ZL_DM_KEEP]
  for (c in ZL_DM_KEEP) x[[c]] <- if (c == "AGE") zl_int(x[[c]], "AGE") else zl_blank(as.character(x[[c]]))
  rownames(x) <- NULL
  x
}

#' @zeal adam_merge_supp zl_tidy
adam_merge_supp <- function(data, supp, qnams = c("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"), numeric = "BMRKR1") {
  zl_need(supp, c("USUBJID", "QNAM", "QVAL"), "The SUPP-- dataset")
  s <- zl_tidy(supp, "SUPPDM")
  s <- s[s$QNAM %in% qnams, , drop = FALSE]
  if ("RDOMAIN" %in% names(s)) {
    extra <- setdiff(unique(s$RDOMAIN[!zl_missing(s$RDOMAIN)]), "DM")
    if (length(extra)) zl_stop("SUPP-- records are not for DM: RDOMAIN ", paste(extra, collapse = ", "))
  }
  if (any(duplicated(s[c("USUBJID", "QNAM")]))) zl_stop("more than one value of a QNAM for a subject")
  for (q in setdiff(qnams, s$QNAM)) zl_note("no ", q, " records in the SUPP-- dataset")
  subj <- unique(s$USUBJID)
  wide <- data.frame(USUBJID = subj, stringsAsFactors = FALSE)
  for (q in qnams) {
    sel <- s$QNAM == q
    v <- zl_blank(s$QVAL[sel])[match(subj, s$USUBJID[sel])]
    wide[[q]] <- if (q %in% numeric) zl_num(v, q) else v
  }
  if (anyDuplicated(data$USUBJID)) zl_stop("left table has duplicate key USUBJID")
  out <- data[setdiff(names(data), qnams)]
  i <- match(out$USUBJID, wide$USUBJID)
  for (q in qnams) out[[q]] <- wide[[q]][i]
  out
}

#' @zeal adam_derive_trt_vars zl_core
adam_derive_trt_vars <- function(data) {
  data$TRT01P <- zl_blank(data$ARM)
  data$TRT01A <- ifelse(zl_missing(data$ACTARMCD) | data$ACTARMCD %in% c("NOTTRT", "SCRNFAIL", "NOTASSGN"), NA, zl_blank(data$ACTARM))
  data
}

#' @zeal adam_derive_trt_dates zl_tidy zl_dates
adam_derive_trt_dates <- function(data, ex) {
  zl_need(ex, c("USUBJID", "EXTRT", "EXDOSE", "EXSTDTC", "EXENDTC"), "EX")
  x <- zl_tidy(ex, "EX")
  dose <- zl_num_or_na(x$EXDOSE)
  trt <- toupper(ifelse(is.na(x$EXTRT), "", x$EXTRT))
  x <- x[!is.na(dose) & (dose > 0 | (dose == 0 & grepl("PLACEBO", trt, fixed = TRUE))), , drop = FALSE]
  s <- zl_parse_dtc(x$EXSTDTC, time = "first")
  e <- zl_parse_dtc(ifelse(zl_missing(x$EXENDTC), x$EXSTDTC, x$EXENDTC), time = "last")
  vars <- c("TRTSDTM", "TRTSTMF", "TRTSDT", "TRTEDTM", "TRTETMF", "TRTEDT", "TRTDURD")
  res <- data.frame(USUBJID = unique(x$USUBJID), stringsAsFactors = FALSE)
  for (v in vars) res[[v]] <- rep(NA_character_, nrow(res))
  for (k in seq_len(nrow(res))) {
    sel <- x$USUBJID == res$USUBJID[k]
    si <- which(sel & !is.na(s$dtm)); ei <- which(sel & !is.na(e$dtm))
    if (length(si)) {  # earliest start; on a tie prefer a start with a collected time
      f <- si[order(s$dtm[si], !is.na(s$tflag[si]), method = "radix")[1]]
      res$TRTSDTM[k] <- s$dtm[f]; res$TRTSTMF[k] <- s$tflag[f]
    }
    if (length(ei)) {  # latest end; on a tie prefer an end with a collected time
      l <- ei[order(e$dtm[ei], is.na(e$tflag[ei]), method = "radix", decreasing = TRUE)[1]]
      res$TRTEDTM[k] <- e$dtm[l]; res$TRTETMF[k] <- e$tflag[l]
    }
  }
  res$TRTSDT <- as.Date(substr(res$TRTSDTM, 1, 10), format = "%Y-%m-%d")
  res$TRTEDT <- as.Date(substr(res$TRTEDTM, 1, 10), format = "%Y-%m-%d")
  res$TRTDURD <- as.integer(res$TRTEDT - res$TRTSDT) + 1L
  if (anyDuplicated(data$USUBJID)) zl_stop("left table has duplicate key USUBJID")
  out <- data[setdiff(names(data), vars)]
  i <- match(out$USUBJID, res$USUBJID)
  for (v in vars) out[[v]] <- res[[v]][i]
  out$TRTSDTM <- as.character(out$TRTSDTM); out$TRTEDTM <- as.character(out$TRTEDTM)
  out$TRTSTMF <- as.character(out$TRTSTMF); out$TRTETMF <- as.character(out$TRTETMF)
  out
}

#' @zeal zl_ds_last zl_tidy zl_dates
# last record per subject (by DSSEQ, missing last) among the DS records where keep is TRUE
zl_ds_last <- function(ds, keep) {
  x <- ds[keep, , drop = FALSE]
  if (!nrow(x)) return(x)
  seq <- zl_num_or_na(x$DSSEQ)
  seq[is.na(seq)] <- Inf
  x <- x[order(-seq, method = "radix"), , drop = FALSE]
  x[!duplicated(x$USUBJID), , drop = FALSE]
}

#' @zeal adam_derive_pop_flags zl_ds_last
adam_derive_pop_flags <- function(data, ds) {
  zl_need(ds, c("USUBJID", "DSDECOD", "DSCAT", "DSSTDTC", "DSSEQ"), "DS")
  x <- zl_tidy(ds, "DS")
  rand <- zl_ds_last(x, x$DSDECOD %in% "RANDOMIZED" & x$DSCAT %in% "PROTOCOL MILESTONE")
  i <- match(data$USUBJID, rand$USUBJID)
  data$RANDDT <- zl_parse_dtc(rand$DSSTDTC[i], date_imputation = "first")$date
  data$ITTFL <- ifelse(is.na(data$RANDDT), "N", "Y")
  data$SAFFL <- ifelse(is.na(data$TRTSDT), "N", "Y")
  data
}

#' @zeal adam_derive_disposition zl_ds_last
adam_derive_disposition <- function(data, ds) {
  zl_need(ds, c("USUBJID", "DSSEQ", "DSDECOD", "DSTERM", "DSCAT", "DSSCAT", "DSSTDTC"), "DS")
  x <- zl_tidy(ds, "DS")
  eot <- zl_ds_last(x, x$DSCAT %in% "DISPOSITION EVENT" & x$DSSCAT %in% "STUDY TREATMENT")
  eos <- zl_ds_last(x, x$DSCAT %in% "DISPOSITION EVENT" & x$DSSCAT %in% "STUDY PARTICIPATION")
  i <- match(data$USUBJID, eot$USUBJID); j <- match(data$USUBJID, eos$USUBJID)
  dt <- eot$DSDECOD[i]; ds_ <- eos$DSDECOD[j]
  data$EOTSTT <- ifelse(!is.na(i), ifelse(dt %in% "COMPLETED", "COMPLETED", "DISCONTINUED"), ifelse(is.na(data$TRTSDT), NA, "ONGOING"))
  data$DCTREAS <- ifelse(!is.na(i) & !dt %in% "COMPLETED", dt, NA)
  data$EOSSTT <- ifelse(!is.na(j), ifelse(ds_ %in% "COMPLETED", "COMPLETED", "DISCONTINUED"), "ONGOING")
  data$EOSDT <- zl_parse_dtc(eos$DSSTDTC[j], date_imputation = "first")$date
  data$EOSDY <- zl_adam_day(data$EOSDT, data$TRTSDT)
  data$DCSREAS <- ifelse(!is.na(j) & !ds_ %in% "COMPLETED", ds_, NA)
  data
}

#' @zeal adam_derive_death zl_ds_last
adam_derive_death <- function(data, ae, ds, days = 30) {
  zl_need(ae, c("USUBJID", "AEDECOD", "AESDTH", "AESTDTC"), "AE")
  zl_need(ds, c("USUBJID", "DSDECOD", "DSTERM", "DSSCAT", "DSSEQ"), "DS")
  a <- zl_tidy(ae, "AE"); d <- zl_tidy(ds, "DS")
  fat <- a[a$AESDTH %in% "Y", , drop = FALSE]
  fat <- fat[zl_order(fat[c("USUBJID", "AESTDTC")]), , drop = FALSE]
  fat <- fat[!duplicated(fat$USUBJID, fromLast = TRUE), , drop = FALSE]
  dsd <- zl_ds_last(d, d$DSDECOD %in% "DEATH" & d$DSSCAT %in% "STUDY PARTICIPATION")
  cutoff <- as.integer(days)
  pd <- zl_parse_dtc(data$DTHDTC, date_imputation = "first")
  dead <- data$DTHFL %in% "Y"
  if (sum(!is.na(pd$date) & !dead)) zl_note(sum(!is.na(pd$date) & !dead), " subjects have a date of death but DTHFL is not Y")
  fc <- fat$AEDECOD[match(data$USUBJID, fat$USUBJID)]
  dsc <- dsd$DSTERM[match(data$USUBJID, dsd$USUBJID)]
  dsc <- ifelse(is.na(match(data$USUBJID, dsd$USUBJID)), NA, sub("^DEATH DUE TO ", "", ifelse(is.na(dsc), "", dsc)))
  has_fat <- data$USUBJID %in% fat$USUBJID
  data$DTHDT <- pd$date
  data$DTHDTF <- pd$dflag
  data$DTHADY <- zl_adam_day(pd$date, data$TRTSDT)
  data$DTHCAUS <- ifelse(!dead, NA, ifelse(has_fat, fc, dsc))
  data$DTHCAT <- ifelse(!dead, NA, ifelse(has_fat, "ADVERSE EVENT",
                        ifelse(!is.na(dsc) & nzchar(dsc) & grepl("PROGRESSIVE DISEASE", dsc, fixed = TRUE), "PROGRESSIVE DISEASE", "OTHER")))
  eld <- as.integer(pd$date - zl_as_date(data$TRTEDT))
  data$LDDTHELD <- eld
  data$LDDTHGR1 <- ifelse(is.na(eld), NA, ifelse(eld <= cutoff, paste0("<=", cutoff), paste0(">", cutoff)))
  data
}

#' @zeal adam_derive_baseline_vitals zl_tidy
adam_derive_baseline_vitals <- function(data, vs) {
  zl_need(vs, c("USUBJID", "VSTESTCD", "VSSTRESN", "VSBLFL"), "VS")
  x <- zl_tidy(vs, "VS")
  x <- x[x$VSBLFL %in% "Y" & x$VSTESTCD %in% c("HEIGHT", "WEIGHT"), , drop = FALSE]
  if (any(duplicated(x[c("USUBJID", "VSTESTCD")]))) zl_stop("more than one baseline HEIGHT or WEIGHT for a subject")
  val <- function(t) { s <- x[x$VSTESTCD == t, , drop = FALSE]; zl_num(s$VSSTRESN, "VSSTRESN")[match(data$USUBJID, s$USUBJID)] }
  ht <- val("HEIGHT"); wt <- val("WEIGHT")
  data$HEIGHTBL <- ht
  data$WEIGHTBL <- wt
  data$BMIBL <- ifelse(!is.na(ht) & !is.na(wt) & ht > 0, zl_round(wt / (ht / 100)^2, 1), NA_real_)
  data
}

#' @zeal adam_derive_age_group zl_core
adam_derive_age_group <- function(data, cutoffs = 45) {
  cuts <- sort(as.numeric(cutoffs))
  fmt <- function(v) ifelse(v == trunc(v), sprintf("%.0f", v), as.character(v))
  labels <- c(paste0("<", fmt(cuts[1])))
  if (length(cuts) > 1) labels <- c(labels, paste0(fmt(head(cuts, -1)), "-<", fmt(cuts[-1])))
  labels <- c(labels, paste0(">=", fmt(cuts[length(cuts)])))
  age <- zl_num(data$AGE, "AGE")
  idx <- vapply(age, function(a) if (is.na(a)) NA_integer_ else as.integer(sum(a >= cuts)) + 1L, 1L)
  data$AGEGR1 <- labels[idx]
  data
}

#' @zeal adam_derive_region zl_core
adam_derive_region <- function(data, mapping = ZL_REGIONS) {
  m <- unlist(mapping)
  c <- as.character(data$COUNTRY)
  hit <- !zl_missing(c) & c %in% names(m)
  data$REGION1 <- ifelse(hit, m[c], NA)
  data$REGION1 <- unname(data$REGION1)
  unm <- unique(c[!zl_missing(c) & !hit])
  if (length(unm)) zl_note("countries without a region: ", paste(sort(unm, method = "radix"), collapse = ", "))
  data
}

#' @zeal adam_finalize zl_dates
adam_finalize <- function(data, dataset = "ADSL") {
  sp <- ZL_ADAM[[toupper(dataset)]]
  if (is.null(sp)) zl_stop("no specification for ", dataset)
  names_ <- vapply(sp$variables, function(v) v$name, "")
  miss <- setdiff(names_, names(data))
  if (length(miss)) zl_stop("variables of the spec not derived yet: ", paste(miss, collapse = ", "))
  out <- data[names_]
  if (any(duplicated(out[sp$keys]))) zl_stop("more than one record per ", paste(sp$keys, collapse = " + "))
  p <- character(0)
  for (v in sp$variables) {
    x <- out[[v$name]]
    x <- switch(v$type,
      date = zl_as_date(x),
      datetime = { s <- as.character(x); ifelse(zl_missing(s), NA, zl_parse_dtc(s)$dtm) },
      integer = zl_int(x, v$name),
      float = zl_num(x, v$name),
      zl_blank(as.character(x)))
    out[[v$name]] <- x
    if (!is.null(v$codelist)) {
      bad <- unique(as.character(x[!is.na(x) & !as.character(x) %in% v$codelist]))
      if (length(bad)) p <- c(p, paste0(v$name, " has values outside its codelist: ", paste(head(bad, 5), collapse = ", ")))
    }
    if (identical(v$core, "Req") && any(zl_missing(x))) p <- c(p, paste0(v$name, " is required but missing for ", sum(zl_missing(x)), " records"))
  }
  zl_check(p)
  rownames(out) <- NULL
  out
}

#' @zeal adam_adae_from_ae zl_tidy
ZL_AE_KEEP <- c("STUDYID", "USUBJID", "AESEQ", "AETERM", "AELLT", "AEDECOD", "AEHLT", "AEHLGT", "AEBODSYS", "AESOC",
                "AESEV", "AESER", "AEREL", "AEACN", "AEOUT", "AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE",
                "AESMIE", "AETOXGR", "AESTDTC", "AEENDTC")
adam_adae_from_ae <- function(data) {
  zl_need(data, ZL_AE_KEEP, "AE")
  x <- zl_tidy(data[ZL_AE_KEEP], "AE")
  if (any(duplicated(x[c("STUDYID", "USUBJID", "AESEQ")]))) zl_stop("AE has more than one record per STUDYID, USUBJID, AESEQ")
  for (c in ZL_AE_KEEP) x[[c]] <- if (c == "AESEQ") zl_int(x[[c]], "AESEQ") else zl_blank(as.character(x[[c]]))
  rownames(x) <- NULL
  x
}

#' @zeal adam_merge_adsl zl_core
adam_merge_adsl <- function(data, adsl, vars = ZL_ADSL_CARRY) {
  zl_need(adsl, c("USUBJID", vars), "ADSL")
  if (anyDuplicated(adsl$USUBJID)) zl_stop("ADSL has more than one row per subject")
  orphan <- !data$USUBJID %in% adsl$USUBJID
  if (any(orphan)) zl_note(sum(orphan), " records of ", length(unique(data$USUBJID[orphan])), " subjects not in ADSL")
  out <- data[setdiff(names(data), vars)]
  i <- match(out$USUBJID, adsl$USUBJID)
  for (v in vars) out[[v]] <- adsl[[v]][i]
  out
}

#' @zeal adam_derive_trt_period zl_core
adam_derive_trt_period <- function(data) {
  data$TRTP <- zl_blank(data$TRT01P)
  data$TRTA <- zl_blank(data$TRT01A)
  data
}

#' @zeal adam_derive_dtm zl_dates
# ISO 8601 imputation (zeal_sdtm.iso8601.impute): datetime text, --DTF (M / D) and --TMF (H / S)
zl_impute <- function(x, date = "first", time = "first", min_date = NULL, max_date = NULL, flag_seconds = TRUE) {
  s <- trimws(as.character(x))
  n <- length(s)
  dtm <- rep(NA_character_, n); dtf <- rep(NA_character_, n); tmf <- rep(NA_character_, n)
  if (is.null(min_date)) min_date <- rep(as.Date(NA), n)
  if (is.null(max_date)) max_date <- rep(as.Date(NA), n)
  bad <- !zl_missing(x) & !zl_iso_ok(x)
  if (any(bad)) zl_stop("not ISO 8601: '", x[which(bad)[1]], "'")
  for (i in which(!zl_missing(x))) {
    t <- s[i]
    y <- as.integer(substr(t, 1, 4))
    if (nchar(t) >= 10) {
      d <- as.Date(substr(t, 1, 10), format = "%Y-%m-%d")
    } else {
      if (date == "none") next
      if (nchar(t) == 7) {
        m <- as.integer(substr(t, 6, 7))
        first <- as.Date(sprintf("%04d-%02d-01", y, m), format = "%Y-%m-%d")
        last <- as.Date(format(first + 31, "%Y-%m-01"), format = "%Y-%m-%d") - 1
        mid <- as.Date(sprintf("%04d-%02d-15", y, m), format = "%Y-%m-%d")
        dtf[i] <- "D"
      } else {
        first <- as.Date(sprintf("%04d-01-01", y), format = "%Y-%m-%d")
        last <- as.Date(sprintf("%04d-12-31", y), format = "%Y-%m-%d")
        mid <- as.Date(sprintf("%04d-06-30", y), format = "%Y-%m-%d")
        dtf[i] <- "M"
      }
      d <- switch(date, first = first, last = last, mid = mid)
      lo <- min_date[i]; hi <- max_date[i]
      if (!is.na(lo) && first <= lo && lo <= last && d < lo) d <- lo
      if (!is.na(hi) && first <= hi && hi <= last && d > hi) d <- hi
    }
    if (nchar(t) >= 16) {
      hm <- substr(t, 12, 16)
      if (nchar(t) >= 19) ss <- substr(t, 18, 19) else {
        ss <- if (time == "first") "00" else "59"
        if (isTRUE(flag_seconds)) tmf[i] <- "S"
      }
    } else {
      hm <- if (time == "first") "00:00" else "23:59"
      ss <- if (time == "first") "00" else "59"
      tmf[i] <- "H"
    }
    dtm[i] <- paste0(format(d, "%Y-%m-%d"), "T", hm, ":", ss)
  }
  list(dtm = dtm, dtf = dtf, tmf = tmf)
}
adam_derive_dtm <- function(data, dtc = "AESTDTC", prefix = "AST", date = "first", time = "first",
                            min_var = NULL, max_var = NULL, flag_seconds = TRUE) {
  if (!grepl("^[A-Z][A-Z0-9]{0,4}$", prefix)) zl_stop(prefix, " is not a variable prefix (e.g. AST)")
  if (!date %in% c("first", "mid", "last", "none")) zl_stop("partial dates are imputed to the first, mid or last day, or none")
  if (!time %in% c("first", "last")) zl_stop("missing times are imputed to the first or last second of the day")
  for (col in c(dtc, min_var, max_var)) if (!col %in% names(data)) zl_stop("no column ", col)
  r <- zl_impute(data[[dtc]], date, time,
                 if (is.null(min_var)) NULL else zl_as_date(data[[min_var]]),
                 if (is.null(max_var)) NULL else zl_as_date(data[[max_var]]), flag_seconds)
  data[[paste0(prefix, "DTM")]] <- r$dtm
  data[[paste0(prefix, "DTF")]] <- r$dtf
  data[[paste0(prefix, "TMF")]] <- r$tmf
  data
}

#' @zeal adam_derive_ae_dates zl_dates
adam_derive_ae_dates <- function(data) {
  n <- nrow(data)
  s <- zl_parse_dtc(data$AESTDTC, date_imputation = "first")
  sd <- s$date; sf <- s$dflag
  t <- zl_as_date(data$TRTSDT)
  same <- !is.na(sf) & !is.na(sd) & !is.na(t) &
    ifelse(sf %in% "D", format(t, "%Y-%m") == format(sd, "%Y-%m"), format(t, "%Y") == format(sd, "%Y"))
  floor_t <- same & t > sd
  sd[floor_t] <- t[floor_t]
  e <- trimws(as.character(data$AEENDTC))
  ed <- rep(as.Date(NA), n); ef <- rep(NA_character_, n)
  full <- !zl_missing(e) & nchar(e) >= 10
  ed[full] <- zl_parse_dtc(e[full])$date
  ym <- !zl_missing(e) & nchar(e) == 7
  if (any(ym)) {
    first_next <- as.Date(paste0(e[ym], "-01"), format = "%Y-%m-%d") + 31
    ed[ym] <- as.Date(format(first_next, "%Y-%m-01"), format = "%Y-%m-%d") - 1
    ef[ym] <- "D"
  }
  yy <- !zl_missing(e) & nchar(e) == 4
  if (any(yy)) { ed[yy] <- as.Date(paste0(substr(e[yy], 1, 4), "-12-31"), format = "%Y-%m-%d"); ef[yy] <- "M" }
  dur <- as.integer(ed - sd) + 1L
  if (any(dur < 1, na.rm = TRUE)) zl_note(sum(dur < 1, na.rm = TRUE), " events end before they start")
  data$ASTDT <- sd; data$ASTDTF <- sf; data$AENDT <- ed; data$AENDTF <- ef
  data$ASTDY <- zl_adam_day(sd, data$TRTSDT); data$AENDY <- zl_adam_day(ed, data$TRTSDT)
  data$ADURN <- dur; data$ADURU <- ifelse(is.na(dur), NA, "DAYS")
  data
}

#' @zeal adam_keep_population zl_core
adam_keep_population <- function(data, flag = "SAFFL") {
  if (!flag %in% names(data)) zl_stop("no column ", flag, ": carry it from ADSL first (Subject data from ADSL)")
  keep <- data[[flag]] %in% "Y"
  if (any(!keep)) zl_note(sum(!keep), " records of ", length(unique(data$USUBJID[!keep])), " subjects outside the population (", flag, " not Y) removed")
  out <- data[keep, , drop = FALSE]
  rownames(out) <- NULL
  out
}

#' @zeal adam_derive_trtemfl zl_dates
adam_derive_trtemfl <- function(data, window = 30) {
  a <- zl_as_date(data$ASTDT); s <- zl_as_date(data$TRTSDT); e <- zl_as_date(data$TRTEDT)
  te <- !is.na(a) & !is.na(s) & !is.na(e) & s <= a & a <= e + as.integer(window)
  data$TRTEMFL <- ifelse(te, "Y", NA)
  data
}

#' @zeal adam_derive_anl01fl zl_core
adam_derive_anl01fl <- function(data, flag = "TRTEMFL") {
  if (!flag %in% names(data)) zl_stop("no column ", flag, " to take the analysis flag from")
  data$ANL01FL <- ifelse(data[[flag]] %in% "Y", "Y", NA)
  data
}

#' @zeal adam_derive_occurrence zl_dates
adam_derive_occurrence <- function(data) {
  n <- nrow(data)
  te <- which(data$TRTEMFL %in% "Y")
  ast <- format(zl_as_date(data$ASTDT), "%Y-%m-%d")
  seq <- zl_num_or_na(data$AESEQ)
  te <- te[order(ifelse(is.na(data$USUBJID[te]), "", data$USUBJID[te]), ast[te], seq[te], te, method = "radix", na.last = TRUE)]
  for (spec in list(c("AOCCFL", "USUBJID"), c("AOCCSFL", "USUBJID", "AEBODSYS"), c("AOCCPFL", "USUBJID", "AEBODSYS", "AEDECOD"))) {
    key <- do.call(paste, c(lapply(spec[-1], function(c) data[[c]][te]), sep = "\r"))
    flag <- rep(NA_character_, n)
    flag[te[!duplicated(key)]] <- "Y"
    data[[spec[1]]] <- flag
  }
  data
}

#' @zeal adam_derive_smq zl_core
zl_query <- function(data, prefix, name, terms, scope = NULL) {
  if (!length(terms)) zl_stop("the query has no terms")
  unseen <- setdiff(terms, data$AEDECOD)
  if (length(unseen)) zl_note("terms of ", prefix, " not in the data: ", paste(sort(unseen, method = "radix"), collapse = ", "))
  hit <- data$AEDECOD %in% terms
  data[[paste0(prefix, "NAM")]] <- ifelse(hit, name, NA)
  if (!is.null(scope)) data[[paste0(prefix, "SC")]] <- ifelse(hit, scope, NA)
  data
}
adam_derive_smq <- function(data, prefix = "SMQ01", name = "", scope = "BROAD", terms = character(0)) {
  if (!scope %in% c("BROAD", "NARROW")) zl_stop("the scope is BROAD or NARROW")
  zl_query(data, prefix, name, terms, scope)
}

#' @zeal adam_derive_cq adam_derive_smq
adam_derive_cq <- function(data, prefix = "CQ01", name = "", terms = character(0)) zl_query(data, prefix, name, terms)

#' @zeal zl_tlg zl_core
# TLG helpers (zeal_sdtm.tlg): the population and its arm columns, and the display formats
zl_fixed <- function(x, digits) if (is.null(x) || is.na(x)) "-" else sprintf(paste0("%.", digits, "f"), zl_round(x, digits))
zl_count_pct <- function(n, denom) ifelse(n == 0 | denom == 0, as.character(n), sprintf("%d (%.1f)", as.integer(n), zl_round(100 * n / denom, 1)))
zl_quantile7 <- function(x, p) {
  n <- length(x)
  if (!n) return(NA_real_)
  h <- (n - 1) * p
  lo <- floor(h)
  if (lo + 1 >= n) return(x[lo + 1])
  x[lo + 1] + (h - lo) * (x[lo + 2] - x[lo + 1])
}
zl_numeric_stats <- function(x, digits = 1) {
  x <- sort(x, method = "radix")
  n <- length(x)
  if (!n) return(c("n" = "0", "Mean (SD)" = "-", "Median" = "-", "Q1, Q3" = "-", "Min, Max" = "-"))
  m <- sum(x) / n
  sd <- if (n > 1) sqrt(sum((x - m)^2) / (n - 1)) else NA_real_
  c("n" = as.character(n),
    "Mean (SD)" = paste0(zl_fixed(m, digits), " (", zl_fixed(sd, digits + 1), ")"),
    "Median" = zl_fixed(zl_quantile7(x, 0.5), digits),
    "Q1, Q3" = paste0(zl_fixed(zl_quantile7(x, 0.25), digits), ", ", zl_fixed(zl_quantile7(x, 0.75), digits)),
    "Min, Max" = paste0(zl_fmt_num(x[1]), ", ", zl_fmt_num(x[n])))
}
zl_population <- function(adsl, trt, pop, what = "ADSL") {
  for (col in c(trt, pop, "USUBJID")) if (!col %in% names(adsl)) zl_stop(what, " has no column ", col)
  u <- zl_text(adsl$USUBJID)
  if (any(is.na(u))) zl_stop(what, " has subjects without USUBJID")
  if (any(duplicated(u))) zl_stop(what, " has more than one record for ", u[duplicated(u)][1])
  keep <- if (is.null(pop)) rep(TRUE, nrow(adsl)) else zl_text(adsl[[pop]]) %in% "Y"
  arm <- zl_text(adsl[[trt]])
  if (sum(keep & is.na(arm))) zl_note(sum(keep & is.na(arm)), " subject(s) of the population without ", trt, " are not counted")
  keep <- keep & !is.na(arm)
  arms <- sort(unique(arm[keep]), method = "radix")
  if (!length(arms)) zl_stop("no subject in the population", if (!is.null(pop)) paste0(" (", pop, " = Y)") else "", " has a ", trt)
  list(data = adsl[keep, , drop = FALSE], arm = arm[keep], arms = arms)
}
zl_tlg_cols <- function(arms, total) c(paste0("TRT", seq_along(arms)), if (isTRUE(total)) "TOTAL")

#' @zeal tlg_demographics zl_tlg
tlg_demographics <- function(data, trt = "TRT01A", pop = "SAFFL",
                             vars = c("AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "REGION1", "WEIGHTBL", "BMIBL"),
                             labels = list(), total = TRUE, digits = 1) {
  if (!length(vars)) zl_stop("choose the variables to summarize")
  miss <- setdiff(vars, names(data))
  if (length(miss)) zl_stop("ADSL has no column ", paste(miss, collapse = ", "))
  d <- suppressWarnings(as.integer(digits))
  if (is.na(d) || d != digits) zl_stop("decimals must be a whole number, not ", digits)
  if (d < 0 || d > 4) zl_stop("decimals must be between 0 and 4")
  p <- zl_population(data, trt, pop)
  cols <- zl_tlg_cols(p$arms, total)
  groups <- lapply(p$arms, function(a) p$arm == a)
  if (isTRUE(total)) groups <- c(groups, list(rep(TRUE, nrow(p$data))))
  n_col <- vapply(groups, sum, integer(1))
  rows <- list(c(VARNAME = "", GROUP = "Subjects, N", STAT = "N", setNames(as.character(n_col), cols)))
  for (v in vars) {
    label <- if (v %in% names(labels)) as.character(labels[[v]]) else v
    x <- p$data[[v]]
    present <- !zl_missing(x)
    num <- suppressWarnings(as.numeric(trimws(as.character(x))))
    numeric <- any(present) && all(!is.na(num[present]) & is.finite(num[present]))
    if (numeric) {
      stats <- lapply(groups, function(g) zl_numeric_stats(num[g & present], d))
      for (s in c("n", "Mean (SD)", "Median", "Q1, Q3", "Min, Max"))
        rows[[length(rows) + 1]] <- c(VARNAME = v, GROUP = label, STAT = s, setNames(vapply(stats, function(st) st[[s]], ""), cols))
      next
    }
    txt <- zl_text(x)
    for (level in sort(unique(txt[present]), method = "radix")) {
      cnt <- vapply(groups, function(g) sum(g & txt %in% level), integer(1))
      rows[[length(rows) + 1]] <- c(VARNAME = v, GROUP = label, STAT = level, setNames(zl_count_pct(cnt, n_col), cols))
    }
    n_miss <- vapply(groups, function(g) sum(g & !present), integer(1))
    if (any(n_miss > 0)) rows[[length(rows) + 1]] <- c(VARNAME = v, GROUP = label, STAT = "Missing", setNames(as.character(n_miss), cols))
  }
  out <- as.data.frame(do.call(rbind, rows), stringsAsFactors = FALSE)
  out <- cbind(ROW = seq_len(nrow(out)), out)
  rownames(out) <- NULL
  out
}

#' @zeal tlg_ae_incidence zl_tlg
tlg_ae_incidence <- function(data, adsl, trt = "TRT01A", pop = "SAFFL", flag = "TRTEMFL",
                             soc = "AEBODSYS", pt = "AEDECOD", total = TRUE, sort = "frequency") {
  if (!sort %in% c("frequency", "alpha")) zl_stop("order is frequency or alpha")
  for (col in c(soc, pt, flag)) if (!col %in% names(data)) zl_stop("ADAE has no column ", col)
  p <- zl_population(adsl, trt, pop)
  cols <- zl_tlg_cols(p$arms, total)
  pop_u <- zl_text(p$data$USUBJID)
  n_arm <- vapply(p$arms, function(a) sum(p$arm == a), integer(1))
  n_col <- c(n_arm, if (isTRUE(total)) length(pop_u))
  keep <- if (is.null(flag)) rep(TRUE, nrow(data)) else zl_text(data[[flag]]) %in% "Y"
  u <- zl_text(data$USUBJID)
  outside <- unique(u[keep & !u %in% pop_u])
  if (length(outside)) zl_note("events of ", length(outside), " subject(s) outside the population are not counted")
  keep <- keep & u %in% pop_u
  hu <- u[keep]
  hs <- zl_text(data[[soc]])[keep]; hs[is.na(hs)] <- "UNCODED"
  hp <- zl_text(data[[pt]])[keep]; hp[is.na(hp)] <- "UNCODED"
  arm_of <- setNames(p$arm, pop_u)
  counts <- function(subj) {
    subj <- unique(subj)
    c(vapply(p$arms, function(a) sum(arm_of[subj] == a), integer(1)), if (isTRUE(total)) length(subj))
  }
  line <- function(label, s, pp, subj) c(SOC = s, PT = pp, LABEL = label, setNames(zl_count_pct(counts(subj), n_col), cols))
  ordered <- function(names, n) {
    if (sort == "alpha") return(names[order(names, method = "radix")])
    names[order(-n, names, method = "radix")]
  }
  any_label <- paste0("Subjects with at least one ", if (identical(flag, "TRTEMFL")) "TEAE" else "adverse event")
  rows <- list(c(SOC = "", PT = "", LABEL = "Subjects, N", setNames(as.character(n_col), cols)),
               line(any_label, "", "", hu))
  socs <- unique(hs)
  for (s in ordered(socs, vapply(socs, function(x) length(unique(hu[hs == x])), integer(1)))) {
    rows[[length(rows) + 1]] <- line(s, s, "", hu[hs == s])
    pts <- unique(hp[hs == s])
    for (pp in ordered(pts, vapply(pts, function(x) length(unique(hu[hs == s & hp == x])), integer(1))))
      rows[[length(rows) + 1]] <- line(pp, s, pp, hu[hs == s & hp == pp])
  }
  out <- as.data.frame(do.call(rbind, rows), stringsAsFactors = FALSE)
  out <- cbind(ROW = seq_len(nrow(out)), out)
  rownames(out) <- NULL
  out
}
