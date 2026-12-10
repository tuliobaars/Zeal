/* SPDX-License-Identifier: MIT
   Zeal SDTM block library for SAS (Base SAS: DATA step, PROC SORT, PROC SQL, PROC FCMP).

   Every Zeal block has one macro here with the same rules as the Python block.
   The code generator (zeal_sdtm.codegen.sascode) copies the sections a pipeline
   uses into the program, with generated macros for the controlled terminology,
   code lists and the declarative SDTM domains.
   Conventions: every macro reads DATA= and writes OUT=; text is $200; missing
   values sort last (as in Python); a failed check stops the program (%ABORT CANCEL).
   A section starts at a line "/* @zeal <name> <needs...> */". */

/* @zeal zl_core */
%macro zl_env(name, default);
  %local v;
  %let v = %sysfunc(sysget(&name));
  %if %length(&v) %then &v;
  %else &default;
%mend zl_env;

%macro zl_fail(msg);
  %put ERROR: &msg;
  %abort cancel;
%mend zl_fail;

/* 1 when dataset DS has variable VAR */
%macro zl_hasvar(ds, var);
  %local id n rc;
  %let id = %sysfunc(open(&ds));
  %if &id = 0 %then 0;
  %else %do;
    %let n = %sysfunc(varnum(&id, &var));
    %let rc = %sysfunc(close(&id));
    %if &n > 0 %then 1; %else 0;
  %end;
%mend zl_hasvar;

/* C or N (blank when absent) */
%macro zl_vartype(ds, var);
  %local id n t rc;
  %let t = ;
  %let id = %sysfunc(open(&ds));
  %if &id > 0 %then %do;
    %let n = %sysfunc(varnum(&id, &var));
    %if &n > 0 %then %let t = %sysfunc(vartype(&id, &n));
    %let rc = %sysfunc(close(&id));
  %end;
  &t
%mend zl_vartype;

/* expression reading VAR as a number / SAS date, whether it is stored as text or as a number */
%macro zl_n(ds, var);
  %if %zl_vartype(&ds, &var) = N %then &var; %else zl_num(&var);
%mend zl_n;
%macro zl_d(ds, var);
  %if %zl_vartype(&ds, &var) = N %then &var; %else zl_pdate(&var, 'none');
%mend zl_d;

%macro zl_need(data=, vars=, what=);
  %local i v miss;
  %let miss = ;
  %do i = 1 %to %sysfunc(countw(&vars, %str( )));
    %let v = %scan(&vars, &i, %str( ));
    %if not %zl_hasvar(&data, &v) %then %let miss = &miss &v;
  %end;
  %if %length(&miss) %then %zl_fail(&what is missing columns: &miss);
%mend zl_need;

/* the variables of a dataset, in order */
%macro zl_varlist(ds, into);
  proc sql noprint;
    select name into :&into separated by ' ' from dictionary.columns
      where libname = 'WORK' and memname = upcase("&ds") order by varnum;
  quit;
%mend zl_varlist;

/* DATA with a row number _ZROW -> OUT */
%macro zl_rownum(data=, out=);
  data &out;
    set &data;
    _zrow = _n_;
  run;
%mend zl_rownum;

/* make VAR numeric (text from CSV inputs is read with the same rules as Python) */
%macro zl_tonum(data=, var=);
  %if %zl_vartype(&data, &var) = C %then %do;
    data &data;
      set &data(rename=(&var=_zconv));
      &var = zl_num(_zconv);
      drop _zconv;
    run;
  %end;
%mend zl_tonum;

/* keep and order VARS */
%macro zl_keep(data=, out=, vars=);
  data &out;
    retain &vars;
    set &data;
    keep &vars;
  run;
%mend zl_keep;

/* stable sort with missing values last (SAS sorts them first) */
%macro zl_sort(data=, by=, out=);
  %local i v keys drops;
  %if %length(&out) = 0 %then %let out = &data;
  %let keys = ; %let drops = ;
  data _zl_srt;
    set &data;
    %do i = 1 %to %sysfunc(countw(&by, %str( )));
      %let v = %scan(&by, &i, %str( ));
      _zm&i = missing(&v);
      %let keys = &keys _zm&i &v;
      %let drops = &drops _zm&i;
    %end;
  run;
  proc sort data=_zl_srt out=&out equals; by &keys; run;
  data &out; set &out; drop &drops; run;
%mend zl_sort;

/* --SEQ: 1, 2, ... within STUDYID / USUBJID of data in that order */
%macro zl_seq(data=, var=);
  data &data;
    set &data;
    length _zk _zprev $400;
    retain _zprev '' _zn 0;
    _zk = catx('|', STUDYID, USUBJID);
    if _n_ = 1 or _zk ne _zprev then _zn = 0;
    _zn + 1;
    &var = _zn;
    _zprev = _zk;
    drop _zk _zprev _zn;
  run;
%mend zl_seq;

/* number of records of DATA where WHERE holds, into the caller's macro variable INTO */
%macro zl_count(data=, where=, into=);
  proc sql noprint;
    select count(*) into :&into trimmed from &data where &where;
  quit;
%mend zl_count;

/* collect a problem in the caller's ZL_P; raise all of them with ZL_RAISE */
%macro zl_problem(text);
  %if %length(&zl_p) %then %let zl_p = &zl_p | &text;
  %else %let zl_p = &text;
%mend zl_problem;
%macro zl_if(data=, where=, text=);
  %local zl_n;
  %zl_count(data=&data, where=&where, into=zl_n);
  %if &zl_n > 0 %then %zl_problem(&text (&zl_n record(s)));
%mend zl_if;
%macro zl_raise;
  %if %length(&zl_p) %then %zl_fail(&zl_p);
%mend zl_raise;
%macro zl_dups(data=, keys=, what=);
  %local zl_n;
  proc sql noprint;
    select count(*) into :zl_n trimmed from
      (select %sysfunc(tranwrd(%sysfunc(compbl(&keys)), %str( ), %str(,))), count(*) as _zc from %unquote(&data)
       group by %sysfunc(tranwrd(%sysfunc(compbl(&keys)), %str( ), %str(,))) having count(*) > 1);
  quit;
  %if &zl_n > 0 %then %zl_problem(&what has duplicate records for &keys);
%mend zl_dups;

/* every column as text, named by the header line */
%macro zl_read_csv(file=, out=);
  %local zl_cols;
  %if not %sysfunc(fileexist(&file)) %then %zl_fail(input file not found: &file);
  data _null_;
    infile "&file" obs=1 lrecl=32767 truncover;
    length _line _cols $32767;
    input _line $char32767.;
    _line = compress(_line, '"' || '0D'x || 'EFBBBF'x);
    do _i = 1 to countw(_line, ',', 'm');
      _cols = catx(' ', _cols, scan(_line, _i, ',', 'm'));
    end;
    call symputx('zl_cols', _cols);
  run;
  data &out;
    infile "&file" dsd firstobs=2 lrecl=32767 truncover encoding='utf-8';
    length &zl_cols $200;
    input (&zl_cols) (:$200.);
  run;
%mend zl_read_csv;

%macro zl_write_csv(data=, file=);
  proc export data=&data outfile="&file" dbms=csv replace; run;
%mend zl_write_csv;

/* @zeal zl_funcs zl_core */
proc fcmp outlib=work.zl_funcs.zeal;
  function zl_yn(s $, allow_blank) $ 200;
    length u $200;
    u = upcase(strip(s));
    if u = '' then do;
      if allow_blank then return ('');
      return ('N');
    end;
    if u = 'Y' or u = 'YES' or u = 'TRUE' or u = '1' then return ('Y');
    if u = 'N' or u = 'NO' or u = 'FALSE' or u = '0' then return ('N');
    return (u);
  endsub;

  function zl_isnum(s $);
    if strip(s) = '' then return (0);
    return (prxmatch('/^\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?\s*$/', trim(s)) > 0);
  endsub;

  function zl_num(s $);
    if zl_isnum(s) then return (input(strip(s), best32.));
    return (.);
  endsub;

  /* complete or partial ISO 8601 date / datetime that is a real calendar date (blank is fine) */
  function zl_iso_ok(s $);
    length t $200;
    t = strip(s);
    if t = '' then return (1);
    if not prxmatch('/^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2})?)?)?)?$/', trim(t)) then return (0);
    n = length(t);
    if n >= 7 then do;
      mo = input(substr(t, 6, 2), 2.);
      if mo < 1 or mo > 12 then return (0);
    end;
    if n >= 10 then do;
      yy = input(substr(t, 1, 4), 4.);
      dd = input(substr(t, 9, 2), 2.);
      lastday = day(intnx('month', mdy(mo, 1, yy), 0, 'end'));
      if dd < 1 or dd > lastday then return (0);
    end;
    if n >= 16 then do;
      if input(substr(t, 12, 2), 2.) > 23 or input(substr(t, 15, 2), 2.) > 59 then return (0);
    end;
    if n >= 19 then do;
      if input(substr(t, 18, 2), 2.) > 59 then return (0);
    end;
    return (1);
  endsub;

  /* collected date -> ISO 8601: ISO kept, DDMONYYYY converted, UN/UNK parts make a partial date */
  function zl_iso(s $) $ 200;
    length t v $200 dy mo $3 yr $4 hh mi ss $2;
    t = strip(s);
    if t = '' then return ('');
    v = prxchange('s/^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})/$1T$2/', 1, trim(t));
    if prxmatch('/^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2})?)?)?)?$/', trim(v)) then return (v);
    rx = prxparse('/^(\d{1,2}|UNK?|UK|XX)[-\/ ]?([A-Z]{3}|UNK?|UK|XXX)[-\/ ]?(\d{4})(?:[ T:](\d{2}):(\d{2})(?::(\d{2}))?)?$/i');
    if not prxmatch(rx, trim(t)) then do;
      call prxfree(rx);
      return (t);
    end;
    dy = upcase(prxposn(rx, 1, trim(t)));
    mo = upcase(prxposn(rx, 2, trim(t)));
    yr = prxposn(rx, 3, trim(t));
    hh = prxposn(rx, 4, trim(t));
    mi = prxposn(rx, 5, trim(t));
    ss = prxposn(rx, 6, trim(t));
    call prxfree(rx);
    if mo = 'UNK' or mo = 'UN' or mo = 'UK' or mo = 'XXX' then return (yr);
    pos = index('JANFEBMARAPRMAYJUNJULAUGSEPOCTNOVDEC', trim(mo));
    if length(trim(mo)) ne 3 or pos = 0 or mod(pos, 3) ne 1 then return (t);
    v = cats(yr, '-', put((pos + 2) / 3, z2.));
    if dy = 'UN' or dy = 'UK' or dy = 'UNK' or dy = 'XX' then return (v);
    v = cats(v, '-', put(input(dy, 2.), z2.));
    if hh ne '' then do;
      v = cats(v, 'T', hh, ':', mi);
      if ss ne '' then v = cats(v, ':', ss);
    end;
    return (v);
  endsub;

  /* SAS date of a complete, valid ISO date (missing when partial or invalid) */
  function zl_cdate(s $);
    length t $200;
    t = strip(s);
    if length(t) < 10 or not zl_iso_ok(t) then return (.);
    return (mdy(input(substr(t, 6, 2), 2.), input(substr(t, 9, 2), 2.), input(substr(t, 1, 4), 4.)));
  endsub;

  function zl_hastime(s $);
    return (not missing(zl_cdate(s)) and length(strip(s)) >= 16);
  endsub;

  /* seconds of the day of a complete datetime, 0 without a time */
  function zl_ctime(s $);
    length t $200;
    t = strip(s);
    if not zl_hastime(t) then return (0);
    sec = 0;
    if length(t) >= 19 then sec = input(substr(t, 18, 2), 2.);
    return (hms(input(substr(t, 12, 2), 2.), input(substr(t, 15, 2), 2.), sec));
  endsub;

  /* SDTM --DY: no day 0, complete dates only */
  function zl_sday(a $, b $);
    da = zl_cdate(a);
    db = zl_cdate(b);
    if missing(da) or missing(db) then return (.);
    d = da - db;
    if d >= 0 then return (d + 1);
    return (d);
  endsub;

  /* ADaM study day of two SAS dates */
  function zl_aday(d, r);
    if missing(d) or missing(r) then return (.);
    x = d - r;
    if x >= 0 then return (x + 1);
    return (x);
  endsub;

  /* 1 when A is on or before B (dates compared as dates; times only when both have one), missing when either is partial */
  function zl_onbefore(a $, b $);
    da = zl_cdate(a);
    db = zl_cdate(b);
    if missing(da) or missing(db) then return (.);
    if da ne db then return (da < db);
    if zl_hastime(a) and zl_hastime(b) then return (zl_ctime(a) <= zl_ctime(b));
    return (1);
  endsub;

  function zl_epoch(dtc $, rfst $, rfen $) $ 20;
    if missing(zl_cdate(dtc)) then return ('');
    if missing(zl_cdate(rfst)) then return ('SCREENING');
    if zl_sday(dtc, rfst) < 1 then return ('SCREENING');
    if missing(zl_cdate(rfen)) then return ('TREATMENT');
    if zl_onbefore(dtc, rfen) = 1 then return ('TREATMENT');
    return ('FOLLOW-UP');
  endsub;

  /* round half away from zero */
  function zl_round(x, d);
    if missing(x) then return (.);
    z = round(abs(x) * 10 ** d, 1e-9);
    return (sign(x) * floor(z + 0.5) / 10 ** d);
  endsub;

  function zl_fmtnum(x) $ 40;
    if missing(x) then return ('');
    if x = int(x) then return (strip(put(x, 32.)));
    return (strip(put(x, best16.)));
  endsub;

  /* ADaM parse_dtc: 1 when S matches the ISO pattern (blank is fine) */
  function zl_dtc_ok(s $);
    if strip(s) = '' then return (1);
    return (prxmatch('/^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2})?)?)?)?$/', trim(strip(s))) > 0);
  endsub;

  /* ADaM parse_dtc: datetime with TIME 'first' / 'last' imputation; partial dates missing unless IMP = 'first' */
  function zl_pdtm(s $, time $, imp $);
    length t $200;
    t = strip(s);
    n = length(t);
    if t = '' or not zl_dtc_ok(t) then return (.);
    yy = input(substr(t, 1, 4), 4.);
    mo = 1;
    dd = 1;
    if n < 10 and imp ne 'first' then return (.);
    if n >= 7 then mo = input(substr(t, 6, 2), 2.);
    if n >= 10 then dd = input(substr(t, 9, 2), 2.);
    if mo < 1 or mo > 12 or dd < 1 or dd > day(intnx('month', mdy(mo, 1, yy), 0, 'end')) then return (.);
    if n >= 16 then do;
      sec = 0;
      if time = 'last' then sec = 59;
      if n >= 19 then sec = input(substr(t, 18, 2), 2.);
      return (dhms(mdy(mo, dd, yy), input(substr(t, 12, 2), 2.), input(substr(t, 15, 2), 2.), sec));
    end;
    if time = 'last' then return (dhms(mdy(mo, dd, yy), 23, 59, 59));
    return (dhms(mdy(mo, dd, yy), 0, 0, 0));
  endsub;

  function zl_pdate(s $, imp $);
    x = zl_pdtm(s, 'first', imp);
    if missing(x) then return (.);
    return (datepart(x));
  endsub;

  /* imputation flags of parse_dtc: date M / D (with IMP = 'first'), time H */
  function zl_dflag(s $, imp $) $ 1;
    n = length(strip(s));
    if imp ne 'first' or strip(s) = '' then return ('');
    if n = 4 then return ('M');
    if n = 7 then return ('D');
    return ('');
  endsub;

  function zl_tflag(s $) $ 1;
    n = length(strip(s));
    if strip(s) = '' or n < 4 then return ('');
    if n < 16 then return ('H');
    return ('');
  endsub;
run;
options cmplib=work.zl_funcs;

/* @zeal zl_link zl_funcs */
/* Link raw EDC rows to DM by SITE_ID / SUBJECT_ID (raw order kept): adds _ZROW, _ZMATCH,
   STUDYID / USUBJID (DM values when linked) and _DM_<var> for each of DMVARS */
%macro zl_link(data=, dm=, out=, dmvars=, what=);
  %local i v sel zl_n;
  %let sel = ;
  %if %length(&dmvars) %then %do i = 1 %to %sysfunc(countw(&dmvars, %str( )));
    %let v = %scan(&dmvars, &i, %str( ));
    %let sel = &sel, d.&v as _dm_&v;
  %end;
  data _zl_r;
    set &data;
    length _zk1 _zk2 $200;
    _zrow = _n_;
    _zk1 = upcase(strip(SITE_ID));
    _zk2 = upcase(strip(SUBJECT_ID));
  run;
  data _zl_d;
    set &dm;
    length _zk1 _zk2 $200;
    _zk1 = upcase(strip(SITEID));
    _zk2 = upcase(strip(SUBJID));
    _zdrow = _n_;
  run;
  /* the last DM record of a key wins, as in Python */
  proc sort data=_zl_d; by _zk1 _zk2 descending _zdrow; run;
  data _zl_d; set _zl_d; by _zk1 _zk2; if first._zk2; run;
  proc sql;
    create table _zl_l as
      select r.*, (d._zk1 is not null) as _zmatch, d.STUDYID as _dm_studyid, d.USUBJID as _dm_usubjid &sel
      from _zl_r as r left join _zl_d as d on r._zk1 = d._zk1 and r._zk2 = d._zk2
      order by r._zrow;
  quit;
  data &out;
    length STUDYID USUBJID $200;
    set _zl_l;
    if _zmatch then do;
      STUDYID = coalescec(strip(_dm_studyid), upcase(strip(STUDY_ID)));
      USUBJID = _dm_usubjid;
    end;
    else do;
      STUDYID = upcase(strip(STUDY_ID));
      USUBJID = catx('-', upcase(strip(STUDY_ID)), upcase(strip(SITE_ID)), upcase(strip(SUBJECT_ID)));
    end;
    drop _zk1 _zk2 _dm_studyid _dm_usubjid;
  run;
  %zl_count(data=&out, where=%str(not _zmatch), into=zl_n);
  %if &zl_n > 0 %then %put NOTE: &zl_n record(s) of &what for subjects not found in DM;
%mend zl_link;

/* @zeal zl_tidy zl_core */
/* trim every text variable; controlled terms (ZL_CODED_<domain>) in upper case */
%macro zl_tidy(data=, out=, domain=);
  %local i v up;
  %let up = ;
  %if %length(&&zl_coded_&domain) %then %do i = 1 %to %sysfunc(countw(&&zl_coded_&domain, %str( )));
    %let v = %scan(&&zl_coded_&domain, &i, %str( ));
    %if %zl_vartype(&data, &v) = C %then %let up = &up &v;
  %end;
  data &out;
    set &data;
    array _zc _character_;
    do over _zc;
      _zc = strip(_zc);
    end;
    %if %length(&up) %then %do;
      array _zu &up;
      do over _zu;
        _zu = upcase(_zu);
      end;
    %end;
  run;
%mend zl_tidy;

/* @zeal sdtm_dm_from_raw zl_funcs */
%macro sdtm_dm_from_raw(data=, out=, args=);
  %local zl_sid zl_n;
  %let zl_sid = ;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_sid trimmed from &args where arg = 'study_id'; quit;
  %end;
  %zl_need(data=&data, vars=&zl_raw_dm, what=RAW_DM);
  data _zl_dm;
    length STUDYID DOMAIN USUBJID SUBJID SITEID INVID $200 AGE 8 AGEU SEX RACE ETHNIC COUNTRY ARMCD ARM
           ACTARMCD ACTARM RFICDTC RFSTDTC RFENDTC DTHDTC DTHFL $200 _zbad 8;
    set &data;
    %if %length(&zl_sid) %then %do; STUDYID = upcase(strip(symget('zl_sid'))); %end;
    %else %do; STUDYID = upcase(strip(STUDY_ID)); %end;
    DOMAIN = 'DM';
    SITEID = upcase(strip(SITE_ID));
    SUBJID = upcase(strip(SUBJECT_ID));
    USUBJID = catx('-', STUDYID, SITEID, SUBJID);
    %if %zl_hasvar(&data, INVESTIGATOR_ID) %then %do; INVID = upcase(strip(INVESTIGATOR_ID)); %end;
    AGE = zl_num(AGE_YRS);
    _zbad = (strip(AGE_YRS) ne '' and (missing(AGE) or AGE ne int(AGE)));
    if not missing(AGE) then AGEU = 'YEARS';
    SEX = upcase(strip(SEX_RAW));
    select (SEX);
      when ('M', 'MALE') SEX = 'M';
      when ('F', 'FEMALE') SEX = 'F';
      when ('U', 'UNKNOWN', 'UNDIFFERENTIATED', '') SEX = 'U';
      otherwise;
    end;
    RACE = upcase(strip(RACE_RAW));
    ETHNIC = upcase(strip(ETHNIC_RAW));
    COUNTRY = upcase(strip(COUNTRY_ISO3));
    ARMCD = upcase(strip(PLANNED_ARM_CD));
    ARM = strip(PLANNED_ARM);
    ACTARMCD = upcase(strip(ACTUAL_ARM_CD));
    ACTARM = strip(ACTUAL_ARM);
    RFICDTC = strip(CONSENT_DATE);
    RFSTDTC = strip(FIRST_DOSE_DATE);
    RFENDTC = strip(LAST_VISIT_DATE);
    DTHDTC = strip(DEATH_DATE);
    if zl_yn(DEATH_FLAG, 1) = 'Y' then DTHFL = 'Y';
  run;
  %zl_count(data=_zl_dm, where=_zbad, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(invalid AGE_YRS for &zl_n subject(s));
  %zl_count(data=(select USUBJID from _zl_dm group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(RAW_DM has duplicate subject keys);
  %zl_keep(data=_zl_dm, out=&out, vars=&zl_vars_dm);
%mend sdtm_dm_from_raw;

/* @zeal sdtm_validate_dm zl_funcs */
%macro sdtm_validate_dm(data=, out=);
  %local zl_p;
  %let zl_p = ;
  %zl_need(data=&data, vars=STUDYID DOMAIN USUBJID SUBJID SITEID SEX RACE ARMCD ARM, what=DM);
  %zl_dups(data=&data, keys=STUDYID USUBJID, what=DM);
  %zl_if(data=&data, where=%str(DOMAIN ne 'DM'), text=DOMAIN must be DM);
  %zl_ct_dm(data=&data);
  %zl_raise;
  data &out; set &data; run;
%mend sdtm_validate_dm;

/* @zeal sdtm_ae_from_raw zl_link */
%macro sdtm_ae_from_raw(data=, dm=, out=);
  %local crit;
  %zl_need(data=&data, vars=&zl_raw_ae, what=RAW_AE);
  %zl_need(data=&dm, vars=USUBJID SITEID SUBJID, what=DM);
  %let crit = %eval(%zl_hasvar(&data, SAE_HOSPITALIZATION) or %zl_hasvar(&data, SAE_LIFE_THREATENING)
               or %zl_hasvar(&data, SAE_DISABILITY) or %zl_hasvar(&data, SAE_CONGENITAL_ANOMALY)
               or %zl_hasvar(&data, SAE_MEDICALLY_IMPORTANT));
  %zl_link(data=&data, dm=&dm, out=_zl_l, dmvars=RFSTDTC, what=RAW_AE);
  data _zl_ae;
    length STUDYID DOMAIN USUBJID $200 AESEQ 8 AETERM AELLT AEDECOD AEHLT AEHLGT AEBODSYS AESOC AESEV AESER AEREL
           AEACN AEOUT AESCONG AESDISAB AESDTH AESHOSP AESLIFE AESMIE AETOXGR AESTDTC AEENDTC $200 AESTDY AEENDY 8;
    set _zl_l;
    STUDYID = upcase(strip(STUDY_ID));
    DOMAIN = 'AE';
    AETERM = strip(VERBATIM_TERM);
    %if %zl_hasvar(&data, LOWEST_LEVEL_TERM) %then %do; AELLT = strip(LOWEST_LEVEL_TERM); %end;
    AEDECOD = upcase(strip(PREFERRED_TERM));
    %if %zl_hasvar(&data, HIGH_LEVEL_TERM) %then %do; AEHLT = strip(HIGH_LEVEL_TERM); %end;
    %if %zl_hasvar(&data, HIGH_LEVEL_GROUP_TERM) %then %do; AEHLGT = strip(HIGH_LEVEL_GROUP_TERM); %end;
    AEBODSYS = upcase(strip(BODY_SYSTEM));
    AESOC = AEBODSYS;
    AESEV = zl_sev(SEVERITY);
    AESDTH = zl_yn(FATAL_FLAG, 0);
    AESER = zl_yn(SERIOUS_FLAG, 0);
    if AESDTH = 'Y' and AESER ne 'Y' then AESER = 'Y';
    AEREL = zl_yn(RELATED_FLAG, 0);
    AEACN = upcase(strip(ACTION_TAKEN));
    AEOUT = upcase(strip(OUTCOME));
    %if &crit %then %do;
      %if %zl_hasvar(&data, SAE_CONGENITAL_ANOMALY) %then %do; AESCONG = zl_yn(SAE_CONGENITAL_ANOMALY, 0); %end; %else %do; AESCONG = 'N'; %end;
      %if %zl_hasvar(&data, SAE_DISABILITY) %then %do; AESDISAB = zl_yn(SAE_DISABILITY, 0); %end; %else %do; AESDISAB = 'N'; %end;
      %if %zl_hasvar(&data, SAE_HOSPITALIZATION) %then %do; AESHOSP = zl_yn(SAE_HOSPITALIZATION, 0); %end; %else %do; AESHOSP = 'N'; %end;
      %if %zl_hasvar(&data, SAE_LIFE_THREATENING) %then %do; AESLIFE = zl_yn(SAE_LIFE_THREATENING, 0); %end; %else %do; AESLIFE = 'N'; %end;
      %if %zl_hasvar(&data, SAE_MEDICALLY_IMPORTANT) %then %do; AESMIE = zl_yn(SAE_MEDICALLY_IMPORTANT, 0); %end; %else %do; AESMIE = 'N'; %end;
    %end;
    AETOXGR = strip(TOX_GRADE);
    AESTDTC = strip(START_DATE);
    AEENDTC = strip(END_DATE);
    /* AESEQ and AESTDY / AEENDY come from the derive_seq / derive_dy steps */
    AESEQ = .; AESTDY = .; AEENDY = .;
  run;
  %zl_sort(data=_zl_ae, by=STUDYID USUBJID AESTDTC AEDECOD);
  %zl_keep(data=_zl_ae, out=&out, vars=&zl_vars_ae);
%mend sdtm_ae_from_raw;

/* @zeal sdtm_validate_ae zl_funcs */
%macro sdtm_validate_ae(data=, out=);
  %local zl_p zl_nc;
  %let zl_p = ;
  %let zl_nc = 0;
  %if %zl_hasvar(&data, AESHOSP) %then %zl_count(data=&data,
    where=%str(not missing(AESCONG) or not missing(AESDISAB) or not missing(AESHOSP) or not missing(AESLIFE) or not missing(AESMIE)),
    into=zl_nc);
  %zl_need(data=&data, vars=STUDYID DOMAIN USUBJID AETERM AEDECOD AEBODSYS AESEV AESER AESTDTC, what=AE);
  %zl_if(data=&data, where=%str(DOMAIN ne 'AE'), text=DOMAIN must be AE);
  %zl_if(data=&data, where=%str(missing(STUDYID) or missing(USUBJID) or missing(AETERM) or missing(AEDECOD)), text=STUDYID USUBJID AETERM or AEDECOD is missing);
  %zl_ct_ae(data=&data);
  %if %zl_hasvar(&data, AESEQ) %then %do;
    %zl_if(data=&data, where=%str(missing(AESEQ)), text=AESEQ is missing (add the Sequence numbers step sdtm_derive_seq));
    %if %length(&zl_p) = 0 %then %zl_dups(data=&data, keys=STUDYID USUBJID AESEQ, what=AE);
  %end;
  data _zl_v;
    set &data;
    _ziso = not (zl_iso_ok(AESTDTC) and zl_iso_ok(AEENDTC));
    _zrev = (zl_onbefore(AESTDTC, AEENDTC) = 0);
    %if &zl_nc > 0 %then %do;  /* criteria collected: AESER=Y needs one criterion Y, AESER=N none */
      _zany = (AESCONG = 'Y' or AESDISAB = 'Y' or AESDTH = 'Y' or AESHOSP = 'Y' or AESLIFE = 'Y' or AESMIE = 'Y');
      _znocrit = (AESER = 'Y' and not _zany);
      _zyescrit = (AESER = 'N' and _zany);
    %end;
    %else %do; _znocrit = 0; _zyescrit = 0; %end;
  run;
  %zl_if(data=_zl_v, where=_ziso, text=AESTDTC or AEENDTC is not ISO 8601);
  %zl_if(data=_zl_v, where=_zrev, text=AEENDTC is before AESTDTC);
  %zl_if(data=_zl_v, where=_znocrit, text=serious AE(s) have no serious criterion set to Y);
  %zl_if(data=_zl_v, where=_zyescrit, text=non-serious AE(s) have a serious criterion set to Y);
  %zl_raise;
  data &out; set &data; run;
%mend sdtm_validate_ae;

/* @zeal sdtm_ex_from_raw zl_link */
%macro sdtm_ex_from_raw(data=, dm=, out=);
  %local zl_n;
  %zl_need(data=&data, vars=&zl_raw_ex, what=RAW_EX);
  %zl_need(data=&dm, vars=STUDYID USUBJID SITEID SUBJID RFSTDTC, what=DM);
  %zl_link(data=&data, dm=&dm, out=_zl_l, dmvars=RFSTDTC, what=RAW_EX);
  data _zl_ex;
    length DOMAIN $200 EXSEQ 8 EXTRT $200 EXDOSE 8 EXDOSU EXDOSFRM EXROUTE EXSTDTC EXENDTC EPOCH $200 EXSTDY EXENDY 8;
    set _zl_l;
    DOMAIN = 'EX';
    EXTRT = upcase(strip(TREATMENT));
    EXDOSE = zl_num(DOSE);
    _zbad = (strip(DOSE) ne '' and missing(EXDOSE));
    EXDOSU = zl_unit(DOSE_UNIT);
    EXDOSFRM = upcase(strip(DOSE_FORM));
    EXROUTE = upcase(strip(ROUTE));
    EXSTDTC = zl_iso(START_DATE);
    EXENDTC = zl_iso(END_DATE);
    EPOCH = 'TREATMENT';
    /* EXSEQ and EXSTDY / EXENDY come from the derive_seq / derive_dy steps */
    EXSEQ = .; EXSTDY = .; EXENDY = .;
  run;
  %zl_count(data=_zl_ex, where=_zbad, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(invalid DOSE in &zl_n record(s));
  %zl_sort(data=_zl_ex, by=STUDYID USUBJID EXSTDTC EXTRT EXENDTC);
  %zl_keep(data=_zl_ex, out=&out, vars=&zl_vars_ex);
%mend sdtm_ex_from_raw;

/* @zeal sdtm_validate_ex zl_funcs */
%macro sdtm_validate_ex(data=, out=);
  %local zl_p;
  %let zl_p = ;
  %zl_need(data=&data, vars=&zl_spec_ex, what=EX);
  %zl_if(data=&data, where=%str(DOMAIN ne 'EX'), text=DOMAIN must be EX);
  %zl_if(data=&data, where=%str(missing(STUDYID) or missing(USUBJID) or missing(EXTRT) or missing(EXSTDTC)),
         text=a required EX variable is missing);
  %zl_if(data=&data, where=%str(missing(EXSEQ)), text=EXSEQ is missing (add the Sequence numbers step sdtm_derive_seq));
  %if %length(&zl_p) = 0 %then %zl_dups(data=&data, keys=STUDYID USUBJID EXSEQ, what=EX);
  data _zl_v;
    set &data;
    _zdose = %zl_n(&data, EXDOSE);
    _zbad = (missing(_zdose) and not missing(EXDOSE)) or (not missing(_zdose) and _zdose < 0);
    _znou = not missing(EXDOSE) and missing(EXDOSU);
    _ziso = not (zl_iso_ok(EXSTDTC) and zl_iso_ok(EXENDTC));
    _zrev = (zl_onbefore(EXSTDTC, EXENDTC) = 0);
  run;
  %zl_if(data=_zl_v, where=_zbad, text=EXDOSE must be a non-negative number);
  %zl_if(data=_zl_v, where=_znou, text=EXDOSU is missing for records with an EXDOSE);
  %zl_if(data=_zl_v, where=_ziso, text=EXSTDTC or EXENDTC is not ISO 8601);
  %zl_if(data=_zl_v, where=_zrev, text=EXENDTC is before EXSTDTC);
  %zl_ct_ex(data=&data);
  %zl_raise;
  data &out; set &data; run;
%mend sdtm_validate_ex;

/* @zeal sdtm_derive_seq zl_core */
/* --SEQ: 1..n within STUDYID / USUBJID by the sort keys (missing last, ties in record order) */
%macro sdtm_derive_seq(data=, out=, args=);
  %local zl_seqv zl_by;
  %let zl_seqv = AESEQ;
  %let zl_by = AESTDTC AEDECOD;
  proc sql noprint;
    select value into :zl_seqv trimmed from &args where arg = 'seq';
    select value into :zl_by separated by ' ' from &args where arg = 'by';
  quit;
  %if not %sysfunc(prxmatch(/^[A-Z]{2}SEQ$/, &zl_seqv)) %then %zl_fail(&zl_seqv is not a sequence variable);
  %zl_need(data=&data, vars=&zl_by, what=the sort keys of &zl_seqv);
  data _zl_q;
    set &data;
    _zrow = _n_;
  run;
  %zl_sort(data=_zl_q, by=STUDYID USUBJID &zl_by _zrow, out=_zl_q2);
  %zl_seq(data=_zl_q2, var=_zseqn);
  proc sort data=_zl_q2; by _zrow; run;
  data &out;
    set _zl_q2;
    &zl_seqv = _zseqn;
    drop _zrow _zseqn;
  run;
%mend sdtm_derive_seq;

/* @zeal sdtm_derive_dy zl_funcs */
/* --DY of each --DTC against DM.RFSTDTC: no day 0, complete dates only */
%macro sdtm_derive_dy(data=, dm=, out=, args=);
  %local zl_dy i v d zl_n;
  %let zl_dy = AESTDY AEENDY;
  proc sql noprint; select value into :zl_dy separated by ' ' from &args where arg = 'dy'; quit;
  %do i = 1 %to %sysfunc(countw(&zl_dy, %str( )));
    %let v = %scan(&zl_dy, &i, %str( ));
    %if not %sysfunc(prxmatch(/^[A-Z]{2}(ST|EN)?DY$/, &v)) %then %zl_fail(&v is not a study-day variable);
    %let d = %substr(&v, 1, %eval(%length(&v) - 2))DTC;
    %if not %zl_hasvar(&data, &d) %then %zl_fail(no column &d to take the study day from);
  %end;
  %zl_count(data=(select USUBJID from &dm group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(DM has more than one record for a subject);
  data _zl_y;
    set &data;
    _zrow = _n_;
  run;
  proc sql;
    create table _zl_y2 as select a.*, d.RFSTDTC as _zref length=200
      from _zl_y as a left join &dm as d on a.USUBJID = d.USUBJID
      order by a._zrow;
  quit;
  data &out;
    set _zl_y2;
    %do i = 1 %to %sysfunc(countw(&zl_dy, %str( )));
      %let v = %scan(&zl_dy, &i, %str( ));
      %let d = %substr(&v, 1, %eval(%length(&v) - 2))DTC;
      &v = zl_sday(&d, _zref);
    %end;
    drop _zrow _zref;
  run;
%mend sdtm_derive_dy;

/* @zeal zl_baseline zl_core */
/* --BLFL = Y on the last non-missing result on or before RFSTDTC within BY (DATA in final order, _ZRFST holds RFSTDTC) */
%macro zl_baseline(data=, p=, by=);
  data _zl_b0 _zl_b1;
    set &data;
    _zbrow = _n_;
    output _zl_b0;
    %if %zl_hasvar(&data, &p.STAT) %then %do; _zok = (&p.STAT ne 'NOT DONE'); %end;
    %else %do; _zok = 1; %end;
    _zok = _zok and not missing(&p.STRESC) and zl_onbefore(&p.DTC, _zrfst) = 1;
    _zdt = dhms(zl_cdate(&p.DTC), 0, 0, zl_ctime(&p.DTC));
    %if %zl_hasvar(&data, VISITNUM) %then %do; _zvis = coalesce(VISITNUM, -1); %end;
    %else %do; _zvis = -1; %end;
    if _zok then output _zl_b1;
  run;
  data _zl_b1; set _zl_b1; keep _zbrow _zdt _zvis STUDYID USUBJID &p.TESTCD &by; run;
  proc sort data=_zl_b1; by STUDYID USUBJID &p.TESTCD &by _zdt _zvis _zbrow; run;
  data _zl_b1; set _zl_b1; by STUDYID USUBJID &p.TESTCD &by; if last.%scan(&p.TESTCD &by, -1, %str( )); keep _zbrow; run;
  proc sql;
    create table _zl_b2 as select a.*, (b._zbrow is not null) as _zbl
      from _zl_b0(drop=_zok _zdt _zvis) as a left join _zl_b1 as b on a._zbrow = b._zbrow
      order by a._zbrow;
  quit;
  data &data;
    set _zl_b2;
    if _zbl then &p.BLFL = 'Y';
    else &p.BLFL = '';
    drop _zbrow _zbl;
  run;
%mend zl_baseline;

/* @zeal sdtm_lb_from_raw zl_link zl_baseline */
%macro sdtm_lb_from_raw(data=, dm=, out=);
  %local zl_n;
  %zl_need(data=&data, vars=&zl_raw_lb, what=RAW_LB);
  %zl_need(data=&dm, vars=STUDYID USUBJID SITEID SUBJID RFSTDTC, what=DM);
  %zl_link(data=&data, dm=&dm, out=_zl_l, dmvars=RFSTDTC, what=RAW_LB);
  data _zl_lb;
    length DOMAIN $200 LBSEQ 8 LBTESTCD LBTEST LBCAT LBORRES LBORRESU LBORNRLO LBORNRHI LBSTRESC $200 LBSTRESN 8
           LBSTRESU $200 LBSTNRLO LBSTNRHI 8 LBNRIND LBSTAT LBREASND LBBLFL $200 VISITNUM 8 VISIT LBDTC $200 LBDY 8
           _zrfst $200 _zunit $20 _zfac _zdec 8;
    set _zl_l;
    _zrfst = _dm_RFSTDTC;
    DOMAIN = 'LB';
    LBTESTCD = upcase(strip(TEST_CODE));
    VISITNUM = zl_num(VISIT_NUM);
    _zbad = (strip(VISIT_NUM) ne '' and missing(VISITNUM));
    _znd = (zl_yn(NOT_DONE, 0) = 'Y');
    LBORRES = strip(RESULT);
    if not (_znd and LBORRES = '') then do;
      LBORRESU = zl_unit(RESULT_UNIT);
      LBORNRLO = strip(REF_LOW);
      LBORNRHI = strip(REF_HIGH);
    end;
    /* original -> standard units (LB_CONVERSIONS) */
    _zunit = ''; _zfac = .; _zdec = .;
    %zl_lb_conversions;
    if LBORRES ne '' then do;
      if _zunit = '' then do;
        LBSTRESC = LBORRES;
        put 'NOTE: no standard-unit conversion for ' LBTESTCD 'in ' LBORRESU;
      end;
      else do;
        LBSTRESU = _zunit;
        if zl_isnum(LBORRES) then do;
          LBSTRESN = zl_round(zl_num(LBORRES) * _zfac, _zdec);
          LBSTRESC = zl_fmtnum(LBSTRESN);
        end;
        else if prxmatch('/^\s*(<=|>=|<|>)\s*[-+]?\d+(\.\d+)?\s*$/', trim(LBORRES)) then do;
          _zrx = prxparse('/^\s*(<=|>=|<|>)\s*([-+]?\d+(\.\d+)?)\s*$/');
          if prxmatch(_zrx, trim(LBORRES)) then
            LBSTRESC = cats(prxposn(_zrx, 1, trim(LBORRES)), zl_fmtnum(zl_round(input(prxposn(_zrx, 2, trim(LBORRES)), best32.) * _zfac, _zdec)));
          call prxfree(_zrx);
        end;
        else LBSTRESC = LBORRES;
        LBSTNRLO = zl_round(zl_num(LBORNRLO) * _zfac, _zdec);
        LBSTNRHI = zl_round(zl_num(LBORNRHI) * _zfac, _zdec);
      end;
    end;
    if not missing(LBSTRESN) and not (missing(LBSTNRLO) and missing(LBSTNRHI)) then do;
      if not missing(LBSTNRLO) and LBSTRESN < LBSTNRLO then LBNRIND = 'LOW';
      else if not missing(LBSTNRHI) and LBSTRESN > LBSTNRHI then LBNRIND = 'HIGH';
      else LBNRIND = 'NORMAL';
    end;
    if _znd then do;
      LBSTAT = 'NOT DONE';
      LBREASND = strip(REASON_NOT_DONE);
    end;
    LBTEST = strip(TEST_NAME);
    LBCAT = upcase(strip(CATEGORY));
    %zl_lb_tests;
    VISIT = upcase(strip(VISIT_NAME));
    LBDTC = zl_iso(COLLECTION_DATE);
    LBSEQ = .; LBDY = .;  /* from the derive_seq / derive_dy steps */
  run;
  %zl_count(data=_zl_lb, where=_zbad, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(invalid VISIT_NUM in &zl_n record(s));
  %zl_sort(data=_zl_lb, by=STUDYID USUBJID LBCAT LBTESTCD VISITNUM LBDTC);
  %zl_baseline(data=_zl_lb, p=LB, by=);
  %zl_keep(data=_zl_lb, out=&out, vars=&zl_vars_lb);
%mend sdtm_lb_from_raw;

/* @zeal sdtm_validate_lb zl_funcs */
%macro sdtm_validate_lb(data=, out=);
  %local zl_p;
  %let zl_p = ;
  %zl_need(data=&data, vars=&zl_spec_lb, what=LB);
  %zl_if(data=&data, where=%str(DOMAIN ne 'LB'), text=DOMAIN must be LB);
  %zl_if(data=&data, where=%str(missing(STUDYID) or missing(USUBJID) or missing(LBTESTCD) or missing(LBTEST)),
         text=a required LB variable is missing);
  %zl_if(data=&data, where=%str(missing(LBSEQ)), text=LBSEQ is missing (add the Sequence numbers step sdtm_derive_seq));
  %if %length(&zl_p) = 0 %then %zl_dups(data=&data, keys=STUDYID USUBJID LBSEQ, what=LB);
  data _zl_v;
    set &data;
    _zndres = not missing(LBSTAT) and not missing(LBORRES);
    _znores = missing(LBSTAT) and missing(LBORRES);
    _zn = %zl_n(&data, LBSTRESN);
    _znum = not missing(LBSTRESN) and missing(_zn);
    _znou = not missing(_zn) and missing(LBSTRESU);
    _ziso = not zl_iso_ok(LBDTC);
  run;
  %zl_if(data=_zl_v, where=_zndres, text=LBORRES is filled for records with LBSTAT NOT DONE);
  %zl_if(data=_zl_v, where=_znores, text=LBORRES is missing for records without LBSTAT NOT DONE);
  %zl_if(data=_zl_v, where=_znum, text=LBSTRESN must be numeric);
  %zl_if(data=_zl_v, where=_znou, text=LBSTRESU is missing for records with a numeric LBSTRESN);
  %zl_if(data=_zl_v, where=_ziso, text=LBDTC is not ISO 8601);
  %zl_dups(data=%str(&data(where=(LBBLFL = 'Y'))), keys=USUBJID LBTESTCD, what=LBBLFL);
  %zl_ct_lb(data=&data);
  %zl_raise;
  data &out; set &data; run;
%mend sdtm_validate_lb;

/* @zeal sdtm_suppdm_from_raw zl_link */
%macro sdtm_suppdm_from_raw(data=, dm=, biomarkers=, out=);
  %zl_need(data=&data, vars=&zl_raw_rand, what=RAW_RAND);
  %zl_need(data=&dm, vars=STUDYID USUBJID SITEID SUBJID, what=DM);
  %zl_link(data=&data, dm=&dm, out=_zl_l, dmvars=, what=RAW_RAND);
  data _zl_s;
    length STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG $200;
    set _zl_l;
    RDOMAIN = 'DM';
    QNAM = 'STRATA1'; QVAL = upcase(strip(STRATUM_1)); %zl_qnam_meta; if QVAL ne '' then output;
    QNAM = 'STRATA2'; QVAL = upcase(strip(STRATUM_2)); %zl_qnam_meta; if QVAL ne '' then output;
    keep STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG;
  run;
  %if %length(&biomarkers) %then %do;
    %zl_need(data=&biomarkers, vars=&zl_raw_biomarker, what=RAW_BIOMARKER);
    %zl_link(data=&biomarkers, dm=&dm, out=_zl_lb2, dmvars=, what=RAW_BIOMARKER);
    data _zl_s2;
      length STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG _zm $200;
      set _zl_lb2;
      RDOMAIN = 'DM';
      _zm = upcase(strip(MARKER));
      if _zm = 'BMK1' then QNAM = 'BMRKR1';
      else if _zm = 'BMK2' then QNAM = 'BMRKR2';
      else do;
        put 'NOTE: biomarker without a SUPPDM QNAM: ' _zm;
        delete;
      end;
      QVAL = strip(RESULT);
      %zl_qnam_meta;
      if QVAL ne '';
      keep STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG;
    run;
    proc append base=_zl_s data=_zl_s2; run;
  %end;
  %zl_sort(data=_zl_s, by=STUDYID USUBJID QNAM);
  %zl_keep(data=_zl_s, out=&out, vars=STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG);
%mend sdtm_suppdm_from_raw;

/* @zeal sdtm_validate_suppdm zl_funcs */
%macro sdtm_validate_suppdm(data=, out=);
  %local zl_p;
  %let zl_p = ;
  %zl_need(data=&data, vars=STUDYID RDOMAIN USUBJID IDVAR IDVARVAL QNAM QLABEL QVAL QORIG, what=SUPPDM);
  %zl_if(data=&data, where=%str(missing(STUDYID) or missing(USUBJID) or missing(QNAM) or missing(QLABEL) or missing(QVAL)),
         text=a required SUPPDM variable is missing);
  %zl_dups(data=&data, keys=STUDYID USUBJID QNAM, what=SUPPDM);
  data _zl_v;
    set &data;
    _zq = not missing(QNAM) and not prxmatch('/^[A-Z][A-Z0-9_]{0,7}$/', trim(QNAM));
    length _zlabel _zorig _ztype $200 _zvalues $400;
    _zlabel = ''; _zorig = ''; _ztype = ''; _zvalues = '';
    %zl_qnam_spec;
    _zlab = (_zlabel ne '' and QLABEL ne _zlabel);
    _zori = (_zorig ne '' and QORIG ne _zorig);
    _znum = (_ztype = 'float' and not zl_isnum(QVAL));
    _zval = (_zvalues ne '' and not indexw(_zvalues, strip(QVAL), '|'));
  run;
  %zl_if(data=_zl_v, where=_zq, text=QNAM must be at most 8 characters upper case starting with a letter);
  %zl_if(data=_zl_v, where=_zlab, text=QLABEL differs from the specification);
  %zl_if(data=_zl_v, where=_zori, text=QORIG differs from the specification);
  %zl_if(data=_zl_v, where=_znum, text=a numeric qualifier QVAL is not a number);
  %zl_if(data=_zl_v, where=_zval, text=QVAL outside the qualifier value list);
  %zl_ct_suppdm(data=&data);
  %zl_raise;
  data &out; set &data; run;
%mend sdtm_validate_suppdm;

/* @zeal adam_adsl_from_dm zl_tidy */
%macro adam_adsl_from_dm(data=, out=, args=);
  %local zl_sf zl_n;
  %let zl_sf = 0;
  %if %length(&args) %then %do;
    proc sql noprint; select (upcase(value) = 'TRUE') into :zl_sf trimmed from &args where arg = 'screen_failures'; quit;
  %end;
  %zl_need(data=&data, vars=&zl_dm_keep, what=DM);
  %zl_tidy(data=&data, out=_zl_a, domain=DM);
  %zl_count(data=(select USUBJID from _zl_a group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(DM: &zl_n subjects have more than one record);
  data _zl_a;
    set _zl_a;
    %if &zl_sf ne 1 %then %do; if ARMCD = 'SCRNFAIL' then delete; %end;
  run;
  %zl_tonum(data=_zl_a, var=AGE);
  %zl_keep(data=_zl_a, out=&out, vars=&zl_dm_keep);
%mend adam_adsl_from_dm;

/* @zeal adam_merge_supp zl_tidy */
%macro adam_merge_supp(data=, supp=, out=, args=);
  %local zl_q zl_num i q zl_n zl_vars;
  %let zl_q = STRATA1 STRATA2 BMRKR1 BMRKR2;
  %let zl_num = BMRKR1;
  %if %length(&args) %then %do;
    /* SELECT INTO leaves the default when the argument is absent */
    proc sql noprint;
      select value into :zl_q separated by ' ' from &args where arg = 'qnams';
      select value into :zl_num separated by ' ' from &args where arg = 'numeric';
    quit;
  %end;
  %zl_need(data=&supp, vars=USUBJID QNAM QVAL, what=The SUPP-- dataset);
  %zl_tidy(data=&supp, out=_zl_s, domain=SUPPDM);
  data _zl_s;
    set _zl_s;
    if indexw("&zl_q", strip(QNAM));
  run;
  %if %zl_hasvar(_zl_s, RDOMAIN) %then %do;
    %zl_count(data=_zl_s, where=%str(not missing(RDOMAIN) and RDOMAIN ne 'DM'), into=zl_n);
    %if &zl_n > 0 %then %zl_fail(SUPP-- records are not for DM);
  %end;
  %zl_count(data=(select USUBJID, QNAM from _zl_s group by USUBJID, QNAM having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(more than one value of a QNAM for a subject);
  %zl_count(data=_zl_s, where=%str(indexw("&zl_num", strip(QNAM)) and not missing(QVAL) and not zl_isnum(QVAL)), into=zl_n);
  %if &zl_n > 0 %then %zl_fail(a numeric qualifier QVAL is not a number);
  %let zl_vars = ;
  %do i = 1 %to %sysfunc(countw(&zl_q, %str( )));
    %let q = %scan(&zl_q, &i, %str( ));
    %if %zl_hasvar(&data, &q) %then %let zl_vars = &zl_vars &q;
  %end;
  data _zl_base;
    set &data;
    _zrow = _n_;
    %if %length(&zl_vars) %then %do; drop &zl_vars; %end;
  run;
  %zl_count(data=(select USUBJID from _zl_base group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(left table has duplicate key USUBJID);
  proc sql;
    create table _zl_m as select b.*
      %do i = 1 %to %sysfunc(countw(&zl_q, %str( )));
        %let q = %scan(&zl_q, &i, %str( ));
        %if %sysfunc(indexw(&zl_num, &q)) %then %do;
          , (select zl_num(s.QVAL) from _zl_s as s where s.USUBJID = b.USUBJID and s.QNAM = "&q") as &q
        %end;
        %else %do;
          , (select s.QVAL from _zl_s as s where s.USUBJID = b.USUBJID and s.QNAM = "&q") as &q length=200
        %end;
      %end;
      from _zl_base as b order by b._zrow;
  quit;
  data &out; set _zl_m; drop _zrow; run;
%mend adam_merge_supp;

/* @zeal adam_derive_trt_vars zl_core */
%macro adam_derive_trt_vars(data=, out=);
  data &out;
    length TRT01P TRT01A $200;
    set &data;
    TRT01P = ARM;
    if missing(ACTARMCD) or ACTARMCD in ('NOTTRT', 'SCRNFAIL', 'NOTASSGN') then TRT01A = '';
    else TRT01A = ACTARM;
  run;
  %zl_move_last(data=&out, vars=TRT01P TRT01A);
%mend adam_derive_trt_vars;

/* @zeal zl_move_last zl_core */
/* move VARS (already in DATA) to the end, in that order (Python appends derived columns) */
%macro zl_move_last(data=, vars=);
  %local all rest i v;
  %zl_varlist(&data, all);
  %let rest = ;
  %do i = 1 %to %sysfunc(countw(&all, %str( )));
    %let v = %scan(&all, &i, %str( ));
    %if not %sysfunc(indexw(%upcase(&vars), %upcase(&v))) %then %let rest = &rest &v;
  %end;
  %zl_keep(data=&data, out=&data, vars=&rest &vars);
%mend zl_move_last;

/* @zeal adam_derive_trt_dates zl_tidy zl_move_last */
%macro adam_derive_trt_dates(data=, ex=, out=);
  %local zl_n zl_bad zl_drop i v;
  %zl_need(data=&ex, vars=USUBJID EXTRT EXDOSE EXSTDTC EXENDTC, what=EX);
  %zl_tidy(data=&ex, out=_zl_x, domain=EX);
  data _zl_x;
    set _zl_x;
    length _zend $200;
    _zdose = %zl_n(_zl_x, EXDOSE);
    if missing(_zdose) or not (_zdose > 0 or (_zdose = 0 and index(upcase(EXTRT), 'PLACEBO'))) then delete;
    _zbad = not (zl_dtc_ok(EXSTDTC) and zl_dtc_ok(EXENDTC));
    _zs = zl_pdtm(EXSTDTC, 'first', 'none');
    _zsf = zl_tflag(EXSTDTC);
    _zend = coalescec(EXENDTC, EXSTDTC);
    _ze = zl_pdtm(_zend, 'last', 'none');
    _zef = zl_tflag(_zend);
    _zsk = (_zsf ne '');
    _zek = (_zef = '');
  run;
  %zl_count(data=_zl_x, where=_zbad, into=zl_bad);
  %if &zl_bad > 0 %then %zl_fail(EX: not an ISO 8601 date in &zl_bad record(s));
  proc sort data=_zl_x(where=(not missing(_zs))) out=_zl_f; by USUBJID _zs _zsk; run;
  data _zl_f; set _zl_f; by USUBJID; if first.USUBJID; keep USUBJID _zs _zsf; run;
  proc sort data=_zl_x(where=(not missing(_ze))) out=_zl_e; by USUBJID descending _ze descending _zek; run;
  data _zl_e; set _zl_e; by USUBJID; if first.USUBJID; keep USUBJID _ze _zef; run;
  %let zl_drop = ;
  %do i = 1 %to 7;
    %let v = %scan(TRTSDTM TRTSTMF TRTSDT TRTEDTM TRTETMF TRTEDT TRTDURD, &i, %str( ));
    %if %zl_hasvar(&data, &v) %then %let zl_drop = &zl_drop &v;
  %end;
  data _zl_base;
    set &data;
    _zrow = _n_;
    %if %length(&zl_drop) %then %do; drop &zl_drop; %end;
  run;
  %zl_count(data=(select USUBJID from _zl_base group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(left table has duplicate key USUBJID);
  proc sql;
    create table _zl_m as
      select b.*, f._zs as TRTSDTM format=e8601dt19., f._zsf as TRTSTMF length=1,
             e._ze as TRTEDTM format=e8601dt19., e._zef as TRTETMF length=1
      from _zl_base as b left join _zl_f as f on b.USUBJID = f.USUBJID left join _zl_e as e on b.USUBJID = e.USUBJID
      order by b._zrow;
  quit;
  data &out;
    set _zl_m;
    TRTSDT = datepart(TRTSDTM);
    TRTEDT = datepart(TRTEDTM);
    if not missing(TRTSDT) and not missing(TRTEDT) then TRTDURD = TRTEDT - TRTSDT + 1;
    format TRTSDT TRTEDT yymmdd10.;
    drop _zrow;
  run;
  %zl_move_last(data=&out, vars=TRTSDTM TRTSTMF TRTSDT TRTEDTM TRTETMF TRTEDT TRTDURD);
%mend adam_derive_trt_dates;

/* @zeal zl_ds_last zl_tidy */
/* last DS record per subject (by DSSEQ, missing last) among records where WHERE holds -> OUT */
%macro zl_ds_last(data=, where=, out=);
  data _zl_dl;
    set &data;
    _zrow = _n_;
    _zseq = %zl_n(&data, DSSEQ);
    if missing(_zseq) then _zseq = constant('BIG');
    if &where;
  run;
  proc sort data=_zl_dl; by USUBJID descending _zseq _zrow; run;
  data &out; set _zl_dl; by USUBJID; if first.USUBJID; run;
%mend zl_ds_last;

/* @zeal adam_derive_pop_flags zl_ds_last zl_move_last */
%macro adam_derive_pop_flags(data=, ds=, out=);
  %zl_need(data=&ds, vars=USUBJID DSDECOD DSCAT DSSTDTC DSSEQ, what=DS);
  %zl_tidy(data=&ds, out=_zl_ds, domain=DS);
  %zl_ds_last(data=_zl_ds, where=%str(DSDECOD = 'RANDOMIZED' and DSCAT = 'PROTOCOL MILESTONE'), out=_zl_rand);
  %zl_rownum(data=&data, out=_zl_rn);
  proc sql;
    create table _zl_m as select a.*, zl_pdate(r.DSSTDTC, 'first') as RANDDT format=yymmdd10.
      from _zl_rn as a left join _zl_rand as r on a.USUBJID = r.USUBJID
      order by a._zrow;
  quit;
  data &out;
    length ITTFL SAFFL $1;
    set _zl_m;
    ITTFL = ifc(missing(RANDDT), 'N', 'Y');
    SAFFL = ifc(missing(%zl_d(_zl_m, TRTSDT)), 'N', 'Y');
    drop _zrow;
  run;
  %zl_move_last(data=&out, vars=RANDDT ITTFL SAFFL);
%mend adam_derive_pop_flags;

/* @zeal adam_derive_disposition zl_ds_last zl_move_last */
%macro adam_derive_disposition(data=, ds=, out=);
  %zl_need(data=&ds, vars=USUBJID DSSEQ DSDECOD DSTERM DSCAT DSSCAT DSSTDTC, what=DS);
  %zl_tidy(data=&ds, out=_zl_ds, domain=DS);
  %zl_ds_last(data=_zl_ds, where=%str(DSCAT = 'DISPOSITION EVENT' and DSSCAT = 'STUDY TREATMENT'), out=_zl_eot);
  %zl_ds_last(data=_zl_ds, where=%str(DSCAT = 'DISPOSITION EVENT' and DSSCAT = 'STUDY PARTICIPATION'), out=_zl_eos);
  %zl_rownum(data=&data, out=_zl_rn);
  proc sql;
    create table _zl_m as select a.*, t.DSDECOD as _zeot length=200, (t.USUBJID is not null) as _zhaseot,
                                 s.DSDECOD as _zeos length=200, (s.USUBJID is not null) as _zhaseos,
                                 zl_pdate(s.DSSTDTC, 'first') as EOSDT format=yymmdd10.
      from _zl_rn as a
      left join _zl_eot as t on a.USUBJID = t.USUBJID left join _zl_eos as s on a.USUBJID = s.USUBJID
      order by a._zrow;
  quit;
  data &out;
    length EOTSTT DCTREAS EOSSTT DCSREAS $200;
    set _zl_m;
    if _zhaseot then do;
      EOTSTT = ifc(_zeot = 'COMPLETED', 'COMPLETED', 'DISCONTINUED');
      if _zeot ne 'COMPLETED' then DCTREAS = _zeot;
    end;
    else if not missing(%zl_d(_zl_m, TRTSDT)) then EOTSTT = 'ONGOING';
    if _zhaseos then do;
      EOSSTT = ifc(_zeos = 'COMPLETED', 'COMPLETED', 'DISCONTINUED');
      if _zeos ne 'COMPLETED' then DCSREAS = _zeos;
    end;
    else EOSSTT = 'ONGOING';
    EOSDY = zl_aday(EOSDT, %zl_d(_zl_m, TRTSDT));
    drop _zrow _zeot _zeos _zhaseot _zhaseos;
  run;
  %zl_move_last(data=&out, vars=EOTSTT DCTREAS EOSSTT EOSDT EOSDY DCSREAS);
%mend adam_derive_disposition;

/* @zeal adam_derive_death zl_ds_last zl_move_last */
%macro adam_derive_death(data=, ae=, ds=, out=, args=);
  %local zl_days;
  %let zl_days = 30;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_days trimmed from &args where arg = 'days'; quit;
  %end;
  %zl_need(data=&ae, vars=USUBJID AEDECOD AESDTH AESTDTC, what=AE);
  %zl_need(data=&ds, vars=USUBJID DSDECOD DSTERM DSSCAT DSSEQ, what=DS);
  %zl_tidy(data=&ae, out=_zl_ae, domain=AE);
  %zl_tidy(data=&ds, out=_zl_ds, domain=DS);
  data _zl_fat; set _zl_ae; _zrow = _n_; if AESDTH = 'Y'; run;
  %zl_sort(data=_zl_fat, by=USUBJID AESTDTC _zrow);
  data _zl_fat; set _zl_fat; by USUBJID notsorted; if last.USUBJID; keep USUBJID AEDECOD; run;
  %zl_ds_last(data=_zl_ds, where=%str(DSDECOD = 'DEATH' and DSSCAT = 'STUDY PARTICIPATION'), out=_zl_dd);
  %zl_rownum(data=&data, out=_zl_rn);
  proc sql;
    create table _zl_m as select a.*, f.AEDECOD as _zfc length=200, (f.USUBJID is not null) as _zhasf,
                                 d.DSTERM as _zdst length=200, (d.USUBJID is not null) as _zhasd
      from _zl_rn as a
      left join _zl_fat as f on a.USUBJID = f.USUBJID left join _zl_dd as d on a.USUBJID = d.USUBJID
      order by a._zrow;
  quit;
  data &out;
    length DTHDTF $1 DTHCAUS DTHCAT LDDTHGR1 _zcause $200;
    set _zl_m;
    DTHDT = zl_pdate(DTHDTC, 'first');
    format DTHDT yymmdd10.;
    if not missing(DTHDT) then DTHDTF = zl_dflag(DTHDTC, 'first');
    DTHADY = zl_aday(DTHDT, %zl_d(_zl_m, TRTSDT));
    if _zhasd then _zcause = prxchange('s/^DEATH DUE TO //', 1, trim(_zdst));
    if DTHFL = 'Y' then do;
      if _zhasf then do;
        DTHCAUS = _zfc;
        DTHCAT = 'ADVERSE EVENT';
      end;
      else do;
        DTHCAUS = _zcause;
        if _zhasd and _zcause ne '' and index(_zcause, 'PROGRESSIVE DISEASE') then DTHCAT = 'PROGRESSIVE DISEASE';
        else DTHCAT = 'OTHER';
      end;
    end;
    _zed = %zl_d(_zl_m, TRTEDT);
    if not missing(DTHDT) and not missing(_zed) then do;
      LDDTHELD = DTHDT - _zed;
      LDDTHGR1 = ifc(LDDTHELD <= &zl_days, "<=&zl_days", ">&zl_days");
    end;
    drop _zrow _zfc _zhasf _zdst _zhasd _zcause _zed;
  run;
  %zl_move_last(data=&out, vars=DTHDT DTHDTF DTHADY DTHCAUS DTHCAT LDDTHELD LDDTHGR1);
%mend adam_derive_death;

/* @zeal adam_derive_baseline_vitals zl_tidy zl_move_last */
%macro adam_derive_baseline_vitals(data=, vs=, out=);
  %local zl_n;
  %zl_need(data=&vs, vars=USUBJID VSTESTCD VSSTRESN VSBLFL, what=VS);
  %zl_tidy(data=&vs, out=_zl_vs, domain=VS);
  data _zl_vs;
    set _zl_vs;
    if VSBLFL = 'Y' and VSTESTCD in ('HEIGHT', 'WEIGHT');
    _zv = %zl_n(_zl_vs, VSSTRESN);
  run;
  %zl_count(data=(select USUBJID, VSTESTCD from _zl_vs group by USUBJID, VSTESTCD having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(more than one baseline HEIGHT or WEIGHT for a subject);
  %zl_rownum(data=&data, out=_zl_rn);
  proc sql;
    create table _zl_m as select a.*,
      (select v._zv from _zl_vs as v where v.USUBJID = a.USUBJID and v.VSTESTCD = 'HEIGHT') as HEIGHTBL,
      (select v._zv from _zl_vs as v where v.USUBJID = a.USUBJID and v.VSTESTCD = 'WEIGHT') as WEIGHTBL
      from _zl_rn as a order by a._zrow;
  quit;
  data &out;
    set _zl_m;
    if not missing(HEIGHTBL) and not missing(WEIGHTBL) and HEIGHTBL > 0 then BMIBL = zl_round(WEIGHTBL / (HEIGHTBL / 100) ** 2, 1);
    drop _zrow;
  run;
  %zl_move_last(data=&out, vars=HEIGHTBL WEIGHTBL BMIBL);
%mend adam_derive_baseline_vitals;

/* @zeal adam_derive_age_group zl_move_last */
%macro adam_derive_age_group(data=, out=, args=);
  %local zl_cuts n i c fmt lab;
  %let zl_cuts = 45;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_cuts separated by ' ' from &args where arg = 'cutoffs' order by input(value, best32.); quit;
  %end;
  %let n = %sysfunc(countw(&zl_cuts, %str( )));
  data &out;
    length AGEGR1 $200;
    set &data;
    _zage = %zl_n(&data, AGE);
    if missing(_zage) then AGEGR1 = '';
    %do i = 1 %to &n;
      %let c = %scan(&zl_cuts, &i, %str( ));
      %if &i = 1 %then %do; else if _zage < &c then AGEGR1 = "<&c"; %end;
      %else %do; else if _zage < &c then AGEGR1 = "%scan(&zl_cuts, %eval(&i - 1), %str( ))-<&c"; %end;
    %end;
    else AGEGR1 = ">=%scan(&zl_cuts, &n, %str( ))";
    drop _zage;
  run;
  %zl_move_last(data=&out, vars=AGEGR1);
%mend adam_derive_age_group;

/* @zeal adam_derive_region zl_move_last */
%macro adam_derive_region(data=, out=, args=);
  %if %length(&args) %then %do;
    data _zl_map; set &args; where arg = 'mapping'; run;
  %end;
  %else %do;
    data _zl_map; set _zl_regions; run;
  %end;
  %zl_rownum(data=&data, out=_zl_rn);
  proc sql;
    create table _zl_m as select a.*, m.value as REGION1 length=200
      from _zl_rn as a left join _zl_map as m on strip(a.COUNTRY) = strip(m.key)
      order by a._zrow;
    select distinct COUNTRY into :zl_unm separated by ', ' from _zl_m where not missing(COUNTRY) and missing(REGION1);
  quit;
  %if &sqlobs > 0 %then %put NOTE: countries without a region: &zl_unm;
  data &out; set _zl_m; drop _zrow; run;
  %zl_move_last(data=&out, vars=REGION1);
%mend adam_derive_region;

/* @zeal adam_finalize zl_funcs */
/* select the specification variables in order; types, codelists and required values (ZL_ADAM_<dataset>) */
%macro adam_finalize(data=, out=, args=);
  %local zl_ds zl_p;
  %let zl_p = ;
  %let zl_ds = ADSL;
  %if %length(&args) %then %do;
    proc sql noprint; select upcase(value) into :zl_ds trimmed from &args where arg = 'dataset'; quit;
  %end;
  %zl_need(data=&data, vars=&&zl_adam_vars_&zl_ds, what=variables of the spec not derived yet);
  %zl_dups(data=&data, keys=&&zl_adam_keys_&zl_ds, what=&zl_ds);
  %zl_raise;
  %zl_adam_&zl_ds(data=&data, out=&out);
%mend adam_finalize;

/* @zeal adam_adae_from_ae zl_tidy */
%macro adam_adae_from_ae(data=, out=);
  %local zl_n;
  %zl_need(data=&data, vars=&zl_ae_keep, what=AE);
  %zl_keep(data=&data, out=_zl_a, vars=&zl_ae_keep);
  %zl_tidy(data=_zl_a, out=_zl_a, domain=AE);
  %zl_count(data=(select STUDYID, USUBJID, AESEQ from _zl_a group by STUDYID, USUBJID, AESEQ having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(AE has more than one record per STUDYID USUBJID AESEQ);
  %zl_tonum(data=_zl_a, var=AESEQ);
  %zl_keep(data=_zl_a, out=&out, vars=&zl_ae_keep);
%mend adam_adae_from_ae;

/* @zeal adam_merge_adsl zl_core */
%macro adam_merge_adsl(data=, adsl=, out=, args=);
  %local zl_vars zl_n i v sel drops;
  %let zl_vars = &zl_adsl_carry;
  %if %length(&args) %then %do;
    proc sql noprint;
      select value into :zl_vars separated by ' ' from &args where arg = 'vars';
    quit;
  %end;
  %zl_need(data=&adsl, vars=USUBJID &zl_vars, what=ADSL);
  %zl_count(data=(select USUBJID from &adsl group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(ADSL has more than one row per subject);
  %let sel = ; %let drops = ;
  %do i = 1 %to %sysfunc(countw(&zl_vars, %str( )));
    %let v = %scan(&zl_vars, &i, %str( ));
    %let sel = &sel, s.&v;
    %if %zl_hasvar(&data, &v) %then %let drops = &drops &v;
  %end;
  data _zl_rn;
    set &data;
    _zrow = _n_;
    %if %length(&drops) %then %do; drop &drops; %end;
  run;
  proc sql;
    create table _zl_m as select a.* &sel
      from _zl_rn as a left join &adsl as s on a.USUBJID = s.USUBJID
      order by a._zrow;
  quit;
  %zl_count(data=_zl_m, where=%str(USUBJID not in (select USUBJID from &adsl)), into=zl_n);
  %if &zl_n > 0 %then %put NOTE: &zl_n records of subjects not in ADSL;
  data &out; set _zl_m; drop _zrow; run;
%mend adam_merge_adsl;

/* @zeal adam_derive_trt_period zl_move_last */
%macro adam_derive_trt_period(data=, out=);
  data &out;
    length TRTP TRTA $200;
    set &data;
    TRTP = TRT01P;
    TRTA = TRT01A;
  run;
  %zl_move_last(data=&out, vars=TRTP TRTA);
%mend adam_derive_trt_period;

/* @zeal adam_derive_dtm zl_move_last */
/* ISO 8601 imputation into <prefix>DTM with the flags <prefix>DTF (M / D) and <prefix>TMF (H / S) */
%macro adam_derive_dtm(data=, out=, args=);
  %local zl_dtc zl_pre zl_date zl_time zl_min zl_max zl_fst zl_fs zl_n;
  %let zl_dtc = AESTDTC; %let zl_pre = AST; %let zl_date = first; %let zl_time = first;
  %let zl_min = ; %let zl_max = ; %let zl_fst = TRUE;
  proc sql noprint;
    select value into :zl_dtc trimmed from &args where arg = 'dtc';
    select value into :zl_pre trimmed from &args where arg = 'prefix';
    select value into :zl_date trimmed from &args where arg = 'date';
    select value into :zl_time trimmed from &args where arg = 'time';
    select value into :zl_min trimmed from &args where arg = 'min_var';
    select value into :zl_max trimmed from &args where arg = 'max_var';
    select upcase(value) into :zl_fst trimmed from &args where arg = 'flag_seconds';
  quit;
  %let zl_fs = %eval(&zl_fst = TRUE);
  %if not %sysfunc(prxmatch(/^[A-Z][A-Z0-9]{0,4}$/, &zl_pre)) %then %zl_fail(&zl_pre is not a variable prefix);
  %zl_need(data=&data, vars=&zl_dtc &zl_min &zl_max, what=&data);
  data &out;
    length &zl_pre.DTF &zl_pre.TMF $1 _zt $200;
    set &data;
    _zt = strip(&zl_dtc);
    _zd = .; _zbad = 0;
    if _zt ne '' and not zl_iso_ok(_zt) then _zbad = 1;
    else if _zt ne '' then do;
      _zn = length(_zt);
      _zy = input(substr(_zt, 1, 4), 4.);
      if _zn >= 10 then _zd = mdy(input(substr(_zt, 6, 2), 2.), input(substr(_zt, 9, 2), 2.), _zy);
      else if "&zl_date" ne "none" then do;
        if _zn = 7 then do;
          _zm = input(substr(_zt, 6, 2), 2.);
          _zf = mdy(_zm, 1, _zy); _zl = intnx('month', _zf, 0, 'end'); _zmid = mdy(_zm, 15, _zy);
          &zl_pre.DTF = 'D';
        end;
        else do;
          _zf = mdy(1, 1, _zy); _zl = mdy(12, 31, _zy); _zmid = mdy(6, 30, _zy);
          &zl_pre.DTF = 'M';
        end;
        if "&zl_date" = "first" then _zd = _zf;
        else if "&zl_date" = "last" then _zd = _zl;
        else _zd = _zmid;
        %if %length(&zl_min) %then %do;
          _zlo = %zl_d(&data, &zl_min);
          if not missing(_zlo) and _zf <= _zlo and _zlo <= _zl and _zd < _zlo then _zd = _zlo;
        %end;
        %if %length(&zl_max) %then %do;
          _zhi = %zl_d(&data, &zl_max);
          if not missing(_zhi) and _zf <= _zhi and _zhi <= _zl and _zd > _zhi then _zd = _zhi;
        %end;
      end;
      if not missing(_zd) then do;
        if _zn >= 16 then do;
          _zh = input(substr(_zt, 12, 2), 2.);
          _zi = input(substr(_zt, 15, 2), 2.);
          if _zn >= 19 then _zs = input(substr(_zt, 18, 2), 2.);
          else do;
            _zs = ifn("&zl_time" = "first", 0, 59);
            if &zl_fs then &zl_pre.TMF = 'S';
          end;
        end;
        else do;
          if "&zl_time" = "first" then do; _zh = 0; _zi = 0; _zs = 0; end;
          else do; _zh = 23; _zi = 59; _zs = 59; end;
          &zl_pre.TMF = 'H';
        end;
        &zl_pre.DTM = dhms(_zd, _zh, _zi, _zs);
      end;
    end;
    format &zl_pre.DTM e8601dt19.;
  run;
  %zl_count(data=&out, where=%str(_zbad = 1), into=zl_n);
  %if &zl_n > 0 %then %zl_fail(&zl_dtc is not ISO 8601 in &zl_n record(s));
  data &out;
    set &out;
    drop _zt _zd _zbad _zn _zy _zm _zf _zl _zmid _zlo _zhi _zh _zi _zs;
  run;
  %zl_move_last(data=&out, vars=&zl_pre.DTM &zl_pre.DTF &zl_pre.TMF);
%mend adam_derive_dtm;

/* @zeal adam_derive_ae_dates zl_move_last */
%macro adam_derive_ae_dates(data=, out=);
  %local zl_n;
  data &out;
    length ASTDTF AENDTF $1 ADURU $200 _ze $200;
    set &data;
    _zt = %zl_d(&data, TRTSDT);
    if not missing(AESTDTC) and not zl_dtc_ok(AESTDTC) then _zbad = 1;
    ASTDT = zl_pdate(AESTDTC, 'first');
    if not missing(ASTDT) then ASTDTF = zl_dflag(AESTDTC, 'first');
    if ASTDTF ne '' and not missing(ASTDT) and not missing(_zt) then do;
      if (ASTDTF = 'D' and year(_zt) = year(ASTDT) and month(_zt) = month(ASTDT)) or
         (ASTDTF = 'M' and year(_zt) = year(ASTDT)) then do;
        if _zt > ASTDT then ASTDT = _zt;
      end;
    end;
    _ze = strip(AEENDTC);
    if length(_ze) >= 10 and _ze ne '' then AENDT = zl_pdate(_ze, 'none');
    else if length(_ze) = 7 then do;
      AENDT = intnx('month', mdy(input(substr(_ze, 6, 2), 2.), 1, input(substr(_ze, 1, 4), 4.)), 0, 'end');
      AENDTF = 'D';
    end;
    else if _ze ne '' then do;
      AENDT = mdy(12, 31, input(substr(_ze, 1, 4), 4.));
      AENDTF = 'M';
    end;
    ASTDY = zl_aday(ASTDT, _zt);
    AENDY = zl_aday(AENDT, _zt);
    if not missing(ASTDT) and not missing(AENDT) then do;
      ADURN = AENDT - ASTDT + 1;
      ADURU = 'DAYS';
      _zneg = (ADURN < 1);
    end;
    format ASTDT AENDT yymmdd10.;
    drop _zt _ze;
  run;
  %zl_count(data=&out, where=%str(_zbad = 1), into=zl_n);
  %if &zl_n > 0 %then %zl_fail(AESTDTC is not an ISO 8601 date in &zl_n record(s));
  %zl_count(data=&out, where=%str(_zneg = 1), into=zl_n);
  %if &zl_n > 0 %then %put NOTE: &zl_n events end before they start;
  data &out; set &out; drop _zbad _zneg; run;
  %zl_move_last(data=&out, vars=ASTDT ASTDTF AENDT AENDTF ASTDY AENDY ADURN ADURU);
%mend adam_derive_ae_dates;

/* @zeal adam_keep_population zl_core */
%macro adam_keep_population(data=, out=, args=);
  %local zl_flag zl_n;
  %let zl_flag = SAFFL;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_flag trimmed from &args where arg = 'flag'; quit;
  %end;
  %if not %zl_hasvar(&data, &zl_flag) %then %zl_fail(no column &zl_flag: carry it from ADSL first);
  %zl_count(data=&data, where=%str(&zl_flag ne 'Y'), into=zl_n);
  %if &zl_n > 0 %then %put NOTE: &zl_n records outside the population (&zl_flag not Y) removed;
  data &out; set &data; if &zl_flag = 'Y'; run;
%mend adam_keep_population;

/* @zeal adam_derive_trtemfl zl_move_last */
%macro adam_derive_trtemfl(data=, out=, args=);
  %local zl_w;
  %let zl_w = 30;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_w trimmed from &args where arg = 'window'; quit;
  %end;
  data &out;
    length TRTEMFL $1;
    set &data;
    _za = %zl_d(&data, ASTDT); _zs = %zl_d(&data, TRTSDT); _ze = %zl_d(&data, TRTEDT);
    if not missing(_za) and not missing(_zs) and not missing(_ze) and _zs <= _za and _za <= _ze + &zl_w then TRTEMFL = 'Y';
    drop _za _zs _ze;
  run;
  %zl_move_last(data=&out, vars=TRTEMFL);
%mend adam_derive_trtemfl;

/* @zeal adam_derive_anl01fl zl_move_last */
%macro adam_derive_anl01fl(data=, out=, args=);
  %local zl_flag;
  %let zl_flag = TRTEMFL;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_flag trimmed from &args where arg = 'flag'; quit;
  %end;
  %if not %zl_hasvar(&data, &zl_flag) %then %zl_fail(no column &zl_flag to take the analysis flag from);
  data &out;
    length ANL01FL $1;
    set &data;
    if &zl_flag = 'Y' then ANL01FL = 'Y';
  run;
  %zl_move_last(data=&out, vars=ANL01FL);
%mend adam_derive_anl01fl;

/* @zeal adam_derive_occurrence zl_move_last */
%macro adam_derive_occurrence(data=, out=);
  data _zl_o;
    set &data;
    _zrow = _n_;
    _zast = %zl_d(&data, ASTDT);
    _zseq = %zl_n(&data, AESEQ);
    _zma = missing(_zast); _zms = missing(_zseq);
  run;
  /* first treatment-emergent event by start date, AESEQ, record order: overall, per body system, per term */
  proc sort data=_zl_o(where=(TRTEMFL = 'Y')) out=_zl_t1; by USUBJID _zma _zast _zms _zseq _zrow; run;
  data _zl_t1; set _zl_t1; by USUBJID; if first.USUBJID; AOCCFL = 'Y'; keep _zrow AOCCFL; run;
  proc sort data=_zl_o(where=(TRTEMFL = 'Y')) out=_zl_t2; by USUBJID AEBODSYS _zma _zast _zms _zseq _zrow; run;
  data _zl_t2; set _zl_t2; by USUBJID AEBODSYS; if first.AEBODSYS; AOCCSFL = 'Y'; keep _zrow AOCCSFL; run;
  proc sort data=_zl_o(where=(TRTEMFL = 'Y')) out=_zl_t3; by USUBJID AEBODSYS AEDECOD _zma _zast _zms _zseq _zrow; run;
  data _zl_t3; set _zl_t3; by USUBJID AEBODSYS AEDECOD; if first.AEDECOD; AOCCPFL = 'Y'; keep _zrow AOCCPFL; run;
  proc sql;
    create table _zl_m as select a.*, t1.AOCCFL length=1, t2.AOCCSFL length=1, t3.AOCCPFL length=1
      from _zl_o as a left join _zl_t1 as t1 on a._zrow = t1._zrow left join _zl_t2 as t2 on a._zrow = t2._zrow
      left join _zl_t3 as t3 on a._zrow = t3._zrow
      order by a._zrow;
  quit;
  data &out; set _zl_m; drop _zrow _zast _zseq _zma _zms; run;
  %zl_move_last(data=&out, vars=AOCCFL AOCCSFL AOCCPFL);
%mend adam_derive_occurrence;

/* @zeal adam_derive_smq zl_move_last */
%macro adam_derive_smq(data=, out=, args=);
  %local zl_prefix zl_name zl_scope;
  proc sql noprint;
    select value into :zl_prefix trimmed from &args where arg = 'prefix';
    select value into :zl_scope trimmed from &args where arg = 'scope';
  quit;
  %if &zl_scope ne BROAD and &zl_scope ne NARROW %then %zl_fail(the scope is BROAD or NARROW);
  %zl_query(data=&data, out=&out, args=&args, prefix=&zl_prefix, scope=&zl_scope);
%mend adam_derive_smq;

%macro zl_query(data=, out=, args=, prefix=, scope=);
  %local zl_n;
  data _zl_terms; set &args; where arg = 'terms'; keep value; run;
  %zl_count(data=_zl_terms, where=1, into=zl_n);
  %if &zl_n = 0 %then %zl_fail(the query has no terms);
  proc sql noprint;
    select value into :zl_qname trimmed from &args where arg = 'name';
    select value into :zl_unseen separated by ', ' from _zl_terms where value not in (select AEDECOD from &data where not missing(AEDECOD));
  quit;
  %if &sqlobs > 0 %then %put NOTE: terms of &prefix not in the data: &zl_unseen;
  %local zl_len zl_new;
  %let zl_len = &prefix.NAM $200;
  %let zl_new = &prefix.NAM;
  %if %length(&scope) %then %do;
    %let zl_len = &zl_len &prefix.SC $200;
    %let zl_new = &zl_new &prefix.SC;
  %end;
  data &out;
    length &zl_len;
    if _n_ = 1 then do;
      declare hash _zh(dataset: '_zl_terms');
      _zh.defineKey('value');
      _zh.defineDone();
      length value $200;
      call missing(value);
    end;
    set &data;
    value = AEDECOD;
    if not missing(AEDECOD) and _zh.find() = 0 then do;
      &prefix.NAM = symget('zl_qname');
      %if %length(&scope) %then %do; &prefix.SC = "&scope"; %end;
    end;
    drop value;
  run;
  %zl_move_last(data=&out, vars=&zl_new);
%mend zl_query;

/* @zeal adam_derive_cq adam_derive_smq */
%macro adam_derive_cq(data=, out=, args=);
  %local zl_prefix;
  proc sql noprint; select value into :zl_prefix trimmed from &args where arg = 'prefix'; quit;
  %zl_query(data=&data, out=&out, args=&args, prefix=&zl_prefix, scope=);
%mend adam_derive_cq;

/* @zeal zl_tlg zl_funcs */
/* TLG helpers (zeal_sdtm.tlg). ZL_TLG_ARG reads one scalar argument into the caller's macro variable.
   ZL_TLG_POP keeps the population with a treatment (_ZARM) and numbers the arm columns (_ZCOL, in sorted
   order; the total is column ZL_NARM + 1), writing _ZL_POP (one row per subject and column) and
   _ZL_N (_ZCOL, _ZN: the N of each column). ZL_TLG_WIDE turns the long rows (_ZORD, _ZCOL, _ZVAL) into
   one column per arm (TRT1, TRT2, ..., TOTAL). */
%macro zl_tlg_arg(args=, name=, into=);
  %if %length(&args) %then %do;
    proc sql noprint; select value into :&into trimmed from &args where arg = "&name"; quit;
  %end;
%mend zl_tlg_arg;

%macro zl_tlg_pop(data=, trt=, pop=, total=);
  %local zl_n zl_nt;
  %zl_need(data=&data, vars=USUBJID &trt &pop, what=ADSL);
  %zl_count(data=(select USUBJID from &data group by USUBJID having count(*) > 1), where=1, into=zl_n);
  %if &zl_n > 0 %then %zl_fail(ADSL has more than one record per subject);
  data _zl_p;
    length _zarm $200;
    set &data;
    _zarm = strip(&trt);
    %if %length(&pop) %then %do; if strip(&pop) = 'Y'; %end;
  run;
  %zl_count(data=_zl_p, where=%str(_zarm = ''), into=zl_nt);
  %if &zl_nt > 0 %then %put NOTE: &zl_nt subject(s) of the population without &trt are not counted;
  proc sql noprint;
    create table _zl_arms as select distinct _zarm from _zl_p where _zarm ne '' order by _zarm;
  quit;
  data _zl_arms; set _zl_arms; _zcol = _n_; run;
  proc sql noprint; select count(*) into :zl_narm trimmed from _zl_arms; quit;
  %if &zl_narm = 0 %then %zl_fail(no subject in the population has a &trt);
  proc sql;
    create table _zl_pop as select p.*, a._zcol from _zl_p as p inner join _zl_arms as a on p._zarm = a._zarm;
  quit;
  %if &total = TRUE %then %do;
    data _zl_pop; set _zl_pop; output; _zcol = &zl_narm + 1; output; run;
  %end;
  proc sql; create table _zl_n as select _zcol, count(*) as _zn from _zl_pop group by _zcol; quit;
%mend zl_tlg_pop;

/* n (pct) of a column, 0 when there is none */
%macro zl_tlg_pct(n, denom);
  ifc(&n = 0 or &denom = 0, strip(put(&n, 32.)), catt(strip(put(&n, 32.)), ' (', strip(put(zl_round(100 * &n / &denom, 1), 32.1)), ')'))
%mend zl_tlg_pct;

%macro zl_tlg_wide(rows=, keys=, out=, total=);
  %local i zl_cols;
  %let zl_cols = ;
  %do i = 1 %to &zl_narm; %let zl_cols = &zl_cols TRT&i; %end;
  %if &total = TRUE %then %let zl_cols = &zl_cols TOTAL;
  data _zl_rw;
    length _zname $8;
    set &rows;
    if _zcol > &zl_narm then _zname = 'TOTAL'; else _zname = cats('TRT', _zcol);
  run;
  proc sort data=_zl_rw; by _zord &keys _zname; run;
  proc transpose data=_zl_rw out=_zl_tw(drop=_name_); by _zord &keys; id _zname; var _zval; run;
  data &out;
    retain ROW &keys &zl_cols;
    set _zl_tw;
    ROW = _n_;
    keep ROW &keys &zl_cols;
  run;
%mend zl_tlg_wide;

/* @zeal tlg_demographics zl_tlg */
%macro tlg_demographics(data=, out=, args=);
  %local zl_trt zl_pop zl_vars zl_total zl_dig zl_sdd zl_narm zl_ord zl_nv zl_nv2 zl_bad zl_npres zl_nmiss i v lab;
  %let zl_trt = TRT01A; %let zl_pop = SAFFL; %let zl_total = TRUE; %let zl_dig = 1;
  %let zl_vars = AGE AGEGR1 SEX RACE ETHNIC REGION1 WEIGHTBL BMIBL;
  %zl_tlg_arg(args=&args, name=trt, into=zl_trt);
  %zl_tlg_arg(args=&args, name=pop, into=zl_pop);
  %zl_tlg_arg(args=&args, name=total, into=zl_total);
  %zl_tlg_arg(args=&args, name=digits, into=zl_dig);
  %if &zl_pop = None %then %let zl_pop = ;
  %if %length(&args) %then %do;
    proc sql noprint; select value into :zl_vars separated by ' ' from &args where arg = 'vars'; quit;
    data _zl_lab; set &args; where arg = 'labels'; run;
  %end;
  %else %do;
    data _zl_lab; length arg $32 key value $200; stop; run;
  %end;
  %if %sysfunc(verify(&zl_dig, 0123456789)) > 0 %then %zl_fail(decimals must be a whole number, not &zl_dig);
  %if &zl_dig > 4 %then %zl_fail(decimals must be between 0 and 4);
  %let zl_sdd = %eval(&zl_dig + 1);
  %zl_need(data=&data, vars=&zl_vars, what=ADSL);
  %zl_tlg_pop(data=&data, trt=&zl_trt, pop=&zl_pop, total=&zl_total);
  /* the N row */
  data _zl_rows;
    length VARNAME $8 GROUP STAT _zval $200;
    set _zl_n;
    _zord = 1; VARNAME = ''; GROUP = 'Subjects, N'; STAT = 'N'; _zval = strip(put(_zn, 32.));
    keep _zord _zcol VARNAME GROUP STAT _zval;
  run;
  %let zl_ord = 1;
  %let zl_nv = %sysfunc(countw(&zl_vars, %str( )));
  %do i = 1 %to &zl_nv;
    %let v = %scan(&zl_vars, &i, %str( ));
    %let lab = &v;
    proc sql noprint; select value into :lab trimmed from _zl_lab where key = "&v"; quit;
    /* numeric when every collected value is a number */
    data _zl_v;
      length _zc $200;
      set _zl_pop;
      %if %zl_vartype(_zl_pop, &v) = N %then %do; _zx = &v; _zc = ifc(missing(&v), '', 'x'); %end;
      %else %do; _zc = strip(&v); _zx = zl_num(_zc); %end;
      _zbad = (_zc ne '' and missing(_zx));
      keep _zcol _zx _zc _zbad;
    run;
    %zl_count(data=_zl_v, where=%str(_zc ne ''), into=zl_npres);
    %zl_count(data=_zl_v, where=%str(_zbad = 1), into=zl_bad);
    %if &zl_npres > 0 and &zl_bad = 0 %then %do;
      /* numeric: n, Mean (SD), Median, Q1, Q3 (type 7), Min, Max by column */
      proc sort data=_zl_v(where=(not missing(_zx))) out=_zl_vs; by _zcol _zx; run;
      data _zl_st;
        length _zs1-_zs5 $200;
        set _zl_vs;
        by _zcol;
        array _zxs{1000000} _temporary_;
        array _zp{3} _temporary_ (0.5 0.25 0.75);
        array _zq{3} _zq1-_zq3;
        retain _zk 0;
        if first._zcol then _zk = 0;
        _zk + 1;
        _zxs{_zk} = _zx;
        if last._zcol then do;
          _zsum = 0;
          do _zj = 1 to _zk; _zsum = _zsum + _zxs{_zj}; end;
          _zm = _zsum / _zk;
          _zss = 0;
          do _zj = 1 to _zk; _zss = _zss + (_zxs{_zj} - _zm) ** 2; end;
          if _zk > 1 then _zsd = sqrt(_zss / (_zk - 1)); else _zsd = .;
          do _zj = 1 to 3;
            _zh = (_zk - 1) * _zp{_zj};
            _zlo = floor(_zh);
            if _zlo + 1 >= _zk then _zq{_zj} = _zxs{_zlo + 1};
            else _zq{_zj} = _zxs{_zlo + 1} + (_zh - _zlo) * (_zxs{_zlo + 2} - _zxs{_zlo + 1});
          end;
          _zs1 = strip(put(_zk, 32.));
          _zs2 = catt(strip(put(zl_round(_zm, &zl_dig), 32.&zl_dig)), ' (',
                      ifc(missing(_zsd), '-', strip(put(zl_round(_zsd, &zl_sdd), 32.&zl_sdd))), ')');
          _zs3 = strip(put(zl_round(_zq1, &zl_dig), 32.&zl_dig));
          _zs4 = catx(', ', strip(put(zl_round(_zq2, &zl_dig), 32.&zl_dig)), strip(put(zl_round(_zq3, &zl_dig), 32.&zl_dig)));
          _zs5 = catx(', ', zl_fmtnum(_zxs{1}), zl_fmtnum(_zxs{_zk}));
          output;
        end;
        keep _zcol _zs1-_zs5;
      run;
      data _zl_add;
        length VARNAME $8 GROUP STAT _zval $200;
        merge _zl_n(in=_zin) _zl_st;
        by _zcol;
        array _zs{5} _zs1-_zs5;
        array _zlab{5} $12 _temporary_ ('n' 'Mean (SD)' 'Median' 'Q1, Q3' 'Min, Max');
        VARNAME = "&v"; GROUP = symget('lab');
        do _zj = 1 to 5;
          _zord = &zl_ord + _zj;
          STAT = _zlab{_zj};
          _zval = _zs{_zj};
          if _zval = '' then _zval = ifc(_zj = 1, '0', '-');
          output;
        end;
        keep _zord _zcol VARNAME GROUP STAT _zval;
      run;
      %let zl_ord = %eval(&zl_ord + 5);
    %end;
    %else %do;
      /* categorical: n (%) of each value, then Missing */
      proc sql;
        create table _zl_lv as select distinct _zc as STAT from _zl_v where _zc ne '' order by STAT;
        create table _zl_ct as select l.STAT, n._zcol, n._zn,
               (select count(*) from _zl_v as v where v._zcol = n._zcol and v._zc = l.STAT) as _zk
          from _zl_lv as l, _zl_n as n;
      quit;
      data _zl_lv; set _zl_lv; _zl = _n_; run;
      proc sql;
        create table _zl_add as select &zl_ord + l._zl as _zord, c._zcol, "&v" as VARNAME length=8,
               symget('lab') as GROUP length=200, c.STAT length=200, c._zk, c._zn
          from _zl_ct as c inner join _zl_lv as l on c.STAT = l.STAT;
        select count(*) into :zl_nv2 trimmed from _zl_lv;
      quit;
      data _zl_add;
        length _zval $200;
        set _zl_add;
        _zval = %zl_tlg_pct(_zk, _zn);
        drop _zk _zn;
      run;
      %let zl_ord = %eval(&zl_ord + &zl_nv2);
      %zl_count(data=_zl_v, where=%str(_zc = ''), into=zl_nmiss);
      %if &zl_nmiss > 0 %then %do;
        %let zl_ord = %eval(&zl_ord + 1);
        proc sql;
          create table _zl_mis as select &zl_ord as _zord, n._zcol, "&v" as VARNAME length=8,
                 symget('lab') as GROUP length=200, 'Missing' as STAT length=200,
                 strip(put((select count(*) from _zl_v as v where v._zcol = n._zcol and v._zc = ''), 32.)) as _zval length=200
            from _zl_n as n;
        quit;
        data _zl_add; set _zl_add _zl_mis; run;
      %end;
    %end;
    data _zl_rows; set _zl_rows _zl_add; run;
  %end;
  %zl_tlg_wide(rows=_zl_rows, keys=VARNAME GROUP STAT, out=&out, total=&zl_total);
%mend tlg_demographics;

/* @zeal tlg_ae_incidence zl_tlg */
%macro tlg_ae_incidence(data=, adsl=, out=, args=);
  %local zl_trt zl_pop zl_flag zl_soc zl_pt zl_total zl_sort zl_narm zl_n zl_any;
  %let zl_trt = TRT01A; %let zl_pop = SAFFL; %let zl_flag = TRTEMFL; %let zl_soc = AEBODSYS; %let zl_pt = AEDECOD;
  %let zl_total = TRUE; %let zl_sort = frequency;
  %zl_tlg_arg(args=&args, name=trt, into=zl_trt);
  %zl_tlg_arg(args=&args, name=pop, into=zl_pop);
  %zl_tlg_arg(args=&args, name=flag, into=zl_flag);
  %zl_tlg_arg(args=&args, name=soc, into=zl_soc);
  %zl_tlg_arg(args=&args, name=pt, into=zl_pt);
  %zl_tlg_arg(args=&args, name=total, into=zl_total);
  %zl_tlg_arg(args=&args, name=sort, into=zl_sort);
  %if &zl_pop = None %then %let zl_pop = ;
  %if &zl_flag = None %then %let zl_flag = ;
  %if &zl_sort ne frequency and &zl_sort ne alpha %then %zl_fail(order is frequency or alpha);
  %zl_need(data=&data, vars=USUBJID &zl_soc &zl_pt &zl_flag, what=ADAE);
  %zl_tlg_pop(data=&adsl, trt=&zl_trt, pop=&zl_pop, total=&zl_total);
  %if &zl_flag = TRTEMFL %then %let zl_any = TEAE; %else %let zl_any = adverse event;
  /* counted events: (subject, column, SOC, PT) */
  data _zl_e;
    length _zsoc _zpt $200;
    set &data;
    %if %length(&zl_flag) %then %do; if strip(&zl_flag) = 'Y'; %end;
    _zsoc = strip(&zl_soc); if _zsoc = '' then _zsoc = 'UNCODED';
    _zpt = strip(&zl_pt); if _zpt = '' then _zpt = 'UNCODED';
    keep USUBJID _zsoc _zpt;
  run;
  %zl_count(data=(select distinct USUBJID from _zl_e where USUBJID not in (select USUBJID from _zl_pop)), where=1, into=zl_n);
  %if &zl_n > 0 %then %put NOTE: events of &zl_n subject(s) outside the population are not counted;
  proc sql;
    create table _zl_ev as select distinct e.USUBJID, p._zcol, e._zsoc, e._zpt
      from _zl_e as e inner join _zl_pop as p on e.USUBJID = p.USUBJID;
    /* order: subjects over every arm (most first), then name */
    create table _zl_so as select _zsoc, count(distinct USUBJID) as _zt from _zl_ev where _zcol <= &zl_narm group by _zsoc;
    create table _zl_po as select _zsoc, _zpt, count(distinct USUBJID) as _zt from _zl_ev where _zcol <= &zl_narm
      group by _zsoc, _zpt;
  quit;
  %if &zl_sort = alpha %then %do;
    proc sort data=_zl_so; by _zsoc; run;
    proc sort data=_zl_po; by _zsoc _zpt; run;
  %end;
  %else %do;
    data _zl_so; set _zl_so; _zneg = -_zt; run;
    proc sort data=_zl_so; by _zneg _zsoc; run;
    data _zl_po; set _zl_po; _zneg = -_zt; run;
    proc sort data=_zl_po; by _zsoc _zneg _zpt; run;
  %end;
  data _zl_so; set _zl_so; _zs = _n_; run;
  data _zl_po; set _zl_po; by _zsoc notsorted; retain _zp; if first._zsoc then _zp = 0; _zp + 1; run;
  /* lines: N, any event, then each SOC followed by its PTs */
  proc sql;
    create table _zl_ln as
      select 1 as _zs, 0 as _zp, '' as SOC length=200, '' as PT length=200, 'Subjects, N' as LABEL length=200, 0 as _zkind from _zl_n(obs=1)
      union all select 2, 0, '', '', "Subjects with at least one &zl_any", 1 from _zl_n(obs=1)
      union all select _zs + 2, 0, _zsoc, '', _zsoc, 2 from _zl_so
      union all select s._zs + 2, p._zp, p._zsoc, p._zpt, p._zpt, 3 from _zl_po as p inner join _zl_so as s on p._zsoc = s._zsoc;
    create table _zl_rows as select l._zs, l._zp, l.SOC, l.PT, l.LABEL, l._zkind, n._zcol, n._zn,
        case l._zkind
          when 0 then n._zn
          when 1 then (select count(distinct USUBJID) from _zl_ev as e where e._zcol = n._zcol)
          when 2 then (select count(distinct USUBJID) from _zl_ev as e where e._zcol = n._zcol and e._zsoc = l.SOC)
          else (select count(distinct USUBJID) from _zl_ev as e where e._zcol = n._zcol and e._zsoc = l.SOC and e._zpt = l.PT)
        end as _zk
      from _zl_ln as l, _zl_n as n
      order by l._zs, l._zp, n._zcol;
  quit;
  data _zl_rows;
    length _zval $200;
    set _zl_rows;
    by _zs _zp;
    retain _zord 0;
    if first._zp then _zord + 1;
    if _zkind = 0 then _zval = strip(put(_zk, 32.));
    else _zval = %zl_tlg_pct(_zk, _zn);
    keep _zord _zcol SOC PT LABEL _zval;
  run;
  %zl_tlg_wide(rows=_zl_rows, keys=SOC PT LABEL, out=&out, total=&zl_total);
%mend tlg_ae_incidence;
