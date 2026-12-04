# The R app's tests, in Python

The R app's test suite (`tests/testthat`: 230 `test_that()` in 20 files) was removed with its R sources. Every R test has one direct Python counterpart in `tests/r_suite/`: one module per R file, one test per `test_that()`, its docstring naming the R test (`R: <file> › <test name>`). Tests that ran once per data scenario in R (`[%s]`) are parametrised over the same four scenarios.

`tests/r_suite/test_mapping.py` fails when an R test has no counterpart (or two), when a counterpart names an R test that does not exist, and when this file is out of date (`python tools/r_suite_mapping.py` writes it).

**230 / 230 R tests have their Python counterpart.**

## test-ae-dictionary.R (9)

On: zeal.tlg.dictionaries: the same checks, one for one

| R test | Python test |
|---|---|
| dictionary names are unique within each hierarchy level (no merged AE groups) | `test_dictionary_names_are_unique_within_each_hierarchy_level` |
| every coded term has its parent levels in the dictionary | `test_every_coded_term_has_its_parent_levels_in_the_dictionary` |
| whole-value codes are decoded at every level | `test_whole_value_codes_are_decoded_at_every_level` |
| unknown codes, plain names and NA pass through unchanged | `test_unknown_codes_plain_names_and_na_pass_through_unchanged` |
| codes embedded in basket names are decoded without partial matches | `test_codes_embedded_in_basket_names_are_decoded_without_partial_matches` |
| recoding keeps factor levels order, NA and column labels | `test_recoding_keeps_factor_levels_order_na_and_column_labels` |
| decode_ae_terms recodes all AE columns and warns about unknown codes | `test_decode_ae_terms_recodes_all_ae_columns_and_warns_about_unknown_codes` |
| decode_ae_terms is silent when every code is known | `test_decode_ae_terms_is_silent_when_every_code_is_known` |
| decoding is idempotent (already-decoded data is left alone) | `test_decoding_is_idempotent` |

## test-app.R (11)

On: zeal.app (modules, populations, the app cache), zeal.host (the pages)

| R test | Python test |
|---|---|
| the teal app builds without warnings | `test_the_app_builds_without_warnings` |
| run_app() returns a Shiny app object | `test_serve_returns_the_apps_server` |
| the UI renders (regression: an unlabeled module group broke ui_teal) | `test_the_pages_render` |
| the UI ships the Gen 4 assets and makes no third-party requests | `test_the_pages_ship_zeals_assets_and_make_no_third_party_requests` |
| option style = FALSE gives the plain teal header | `test_option_color_mode_starts_the_pages_dark` |
| every module group has a label and all module labels are unique | `test_every_module_group_has_a_label_and_all_module_labels_are_unique` |
| every module only refers to datasets that exist | `test_every_module_only_refers_to_datasets_that_exist` |
| module-specific filters: mapping refers to real modules and filter ids | `test_module_specific_filters_mapping_refers_to_real_modules_and_filter_ids` |
| the classic modules, the new way: safety modules with their bridge, the efficacy modules back | `test_the_classic_modules_the_new_way` |
| the File viewer points at files that exist | `test_the_file_viewer_points_at_files_that_exist` |
| exploratory plot modules get the app's default ggplot2 theme where supported | `test_plots_get_the_apps_default_theme_where_none_is_set` |

## test-ard-templates.R (13)

On: zeal.ard + the {cards} runtime (zeal.tlg.lib.cards) on the bundled study and a sample study; tern tables cell by cell

| R test | Python test |
|---|---|
| four outputs written with cards + gtsummary, each the ARD of a tern output | `test_four_outputs_written_with_cards_gtsummary_each_the_ard_of_a_tern_output` |
| the ARD code runs without the display packages, and skips only the display | `test_the_ard_code_runs_without_the_display_and_skips_only_the_display` |
| without {gtsummary}, the catalog shows a native output's ARD (its code without the display) | `test_the_catalog_shows_a_native_outputs_ard_its_code_without_the_display` |
| DMT01_ARD: summary statistics and counts, by arm and for all patients | `test_dmt01_ard_summary_statistics_and_counts_by_arm_and_for_all_patients` |
| AET01_ARD: patients with each kind of AE, the number of AEs | `test_aet01_ard_patients_with_each_kind_of_ae_the_number_of_aes` |
| AET02_ARD: patients and AEs in all, per body system and per term; the most frequent first | `test_aet02_ard_patients_and_aes_in_all_per_body_system_and_per_term_the_most_frequent_first` |
| DST01_ARD: study and treatment status, reasons for discontinuation (N: all patients) | `test_dst01_ard_study_and_treatment_status_reasons_for_discontinuation` |
| each native ARD has the numbers of the ARD translated from its tern output | `test_each_native_ard_has_the_numbers_of_the_ard_translated_from_its_tern_output` |
| DMT01_ARD has the numbers of the DMT01 table, cell by cell | `test_dmt01_ard_has_the_numbers_of_the_dmt01_table_cell_by_cell` |
| AET01_ARD has the numbers of the AET01 table, cell by cell | `test_aet01_ard_has_the_numbers_of_the_aet01_table_cell_by_cell` |
| AET02_ARD has the numbers of the AET02 table, cell by cell | `test_aet02_ard_has_the_numbers_of_the_aet02_table_cell_by_cell` |
| DST01_ARD has the numbers of the DST01 table, cell by cell | `test_dst01_ard_has_the_numbers_of_the_dst01_table_cell_by_cell` |
| the display tables are made from the ARDs ({gtsummary}) | `test_the_display_tables_are_made_from_the_ards` |

## test-ard.R (13)

On: zeal.codegen.ard (the {cards} translation), zeal.ard (running it), the numbers recomputed with pandas

| R test | Python test |
|---|---|
| every template translates; the script is valid R and leaves rtables behind | `test_every_template_translates_the_script_is_valid_r_and_leaves_rtables_behind` |
| tables become cards calls: hierarchies, denominators, total column, sorting | `test_tables_become_cards_calls_hierarchies_denominators_total_column_sorting` |
| statistics follow the column types of the run, or are decided when the code runs | `test_statistics_follow_the_column_types_of_the_run_or_are_decided_when_the_code_runs` |
| what has no cards translation is a TODO with its R code, never dropped | `test_what_has_no_cards_translation_is_a_todo_with_its_r_code_never_dropped` |
| AET02: patients and events in all, per body system and per term | `test_aet02_patients_and_events_in_all_per_body_system_and_per_term` |
| AET01: patients with each flag; DMT01: summary statistics and counts | `test_aet01_patients_with_each_flag_dmt01_summary_statistics_and_counts` |
| AET04: patients by their worst grade; AET10: terms in at least 5% of an arm | `test_aet04_patients_by_their_worst_grade_aet10_terms_in_at_least_5pct_of_an_arm` |
| DST01, ENROLLMENT01, CMT01A: row groups, their filters, counts and order | `test_dst01_enrollment01_cmt01a_row_groups_their_filters_counts_and_order` |
| LBT01, EGT03: statistics within row groups; row percentages | `test_lbt01_egt03_statistics_within_row_groups_row_percentages` |
| VST02, LBT04: patients with low / high values, baseline abnormalities left out | `test_vst02_lbt04_patients_with_low_high_values_baseline_abnormalities_left_out` |
| the ARD matches the rtables table of the TLG Catalog (tern) | `test_the_ard_matches_the_rtables_table_of_the_tlg_catalog` |
| ard_code() and ard(): the ARD of R code or of a TLG Catalog output | `test_ard_code_and_ard_the_ard_of_r_code_or_of_a_tlg_catalog_output` |
| running the ARD code: errors are reported, a display problem never hides the ARD | `test_running_the_ard_code_errors_are_reported_a_display_problem_never_hides_the_ard` |

## test-blocks.R (22)

On: zeal.r.graph (code <-> graph, compile clean / debug, problems), zeal.graph (running blocks, caches), the registry

| R test | Python test |
|---|---|
| every TLG template becomes blocks and back into the same code | `test_every_tlg_template_becomes_blocks_and_back_into_the_same_code` |
| block by block, every template computes the same values as its code | `test_block_by_block_every_template_computes_the_same_values_as_its_code` |
| pipes become stacks, whole-argument variables become wires, comments become notes | `test_pipes_become_stacks_whole_argument_variables_become_wires_comments_become_notes` |
| ggplot2 layers are added with +; other statements are code blocks | `test_ggplot2_layers_are_added_with_plus_other_statements_are_code_blocks` |
| variables resolve to their last assignment before the block | `test_variables_resolve_to_their_last_assignment_before_the_block` |
| stacked blocks become one chain, named after its last named block; new chains get a name | `test_stacked_blocks_become_one_chain_named_after_its_last_named_block_new_chains_get_a_name` |
| a bypassed block passes its input through | `test_a_bypassed_block_passes_its_input_through` |
| problems are reported on their block; the blocks after them wait | `test_problems_are_reported_on_their_block_the_blocks_after_them_wait` |
| a loop is reported, not followed | `test_a_loop_is_reported_not_followed` |
| long code is wrapped readably and parses to the same expression | `test_long_code_is_wrapped_readably_and_parses_to_the_same_expression` |
| blocks run one by one: sizes, values and the result | `test_blocks_run_one_by_one_sizes_values_and_the_result` |
| a failing block shows its error; the blocks after it wait; the others still run | `test_a_failing_block_shows_its_error_the_blocks_after_it_wait_the_others_still_run` |
| values are cached per block: a change only re-runs the blocks after it | `test_values_are_cached_per_block_a_change_only_re_runs_the_blocks_after_it` |
| a code block that assigns nothing (e.g. set.seed) runs (regression) | `test_a_code_block_that_assigns_nothing_runs` |
| packages the code needs are checked first | `test_packages_the_code_needs_are_checked_first` |
| the result: the graph's choice, else `result`, else the last output nobody uses | `test_the_result_the_graphs_choice_else_result_else_the_last_output_nobody_uses` |
| values are described for the blocks' status line | `test_values_are_described_for_the_blocks_status_line` |
| the registry: one entry per function, valid categories and editors | `test_the_registry_one_entry_per_function_valid_categories_and_editors` |
| every palette block can be added and compiled | `test_every_palette_block_can_be_added_and_compiled` |
| a canvas built from scratch attaches the packages its blocks need | `test_a_canvas_built_from_scratch_attaches_the_packages_its_blocks_need` |
| every template's blocks compile without problems against the registry | `test_every_templates_blocks_compile_without_problems_against_the_registry` |
| on the canvas, every template gives the same result as in the TLG Catalog | `test_on_the_canvas_every_template_gives_the_same_result_as_in_the_tlg_catalog` |

## test-canvas.R (14)

On: zeal.host's canvas page and Shiny stand-in, zeal_editor.js, zeal_tutorial.js

| R test | Python test |
|---|---|
| the canvas page carries its configuration and assets | `test_the_canvas_page_carries_its_configuration_and_assets` |
| the canvas height option is validated | `test_the_canvas_height_option_is_validated` |
| the canvas moves aside from controls floating over it, and fills its height | `test_the_canvas_moves_aside_from_controls_floating_over_it_and_fills_its_height` |
| the Tutorial is a button on the canvas page, with a canvas of its own | `test_the_tutorial_is_a_button_on_the_canvas_page_with_a_canvas_of_its_own` |
| teal's report and code buttons are turned off when teal can | `test_the_canvas_pages_toolbar_is_its_own` |
| the lessons start from valid R code and existing templates | `test_the_lessons_start_from_valid_r_code_and_existing_templates` |
| the canvas script and styles are self-contained | `test_the_canvas_script_and_styles_are_self_contained` |
| a graph from the browser gets its R types back | `test_a_graph_from_the_browser_gets_its_r_types_back` |
| a template's graph is cached and knows where it comes from | `test_a_templates_graph_is_cached_and_knows_where_it_comes_from` |
| the status message sends each list of columns once | `test_the_status_message_sends_each_list_of_columns_once` |
| outputs: the problem of a block, a layout, a value | `test_outputs_the_problem_of_a_block_a_layout_a_value` |
| the canvas server runs a graph on the filtered data and shows the result | `test_the_canvas_server_runs_a_graph_and_shows_the_result` |
| the Code pane shows the canvas as an ARD: its code, the ARD and its display table | `test_the_code_pane_shows_the_canvas_as_an_ard` |
| pasted code becomes a graph, or a message saying what is wrong | `test_pasted_code_becomes_a_graph_or_a_message_saying_what_is_wrong` |

## test-cm-dictionary.R (3)

On: zeal.tlg.dictionaries, on every data scenario

| R test | Python test |
|---|---|
| every medication has a distinct name, a reported name and a class | `test_every_medication_has_a_distinct_name_a_reported_name_and_a_class` |
| decoding keeps rows, labels and factor-ness; unknown codes are kept with a warning | `test_decoding_keeps_rows_labels_and_factor_ness_unknown_codes_are_kept_with_a_warning` |
| [%s] ADCM has real medication names, and as many medications as before | `test_adcm_has_real_medication_names_and_as_many_medications_as_before` |

## test-code-deck.R (5)

On: zeal.codegen.deck (R v1, R v2.0, SAS, Python), zeal_editor.js, zeal_highlight.js (node)

| R test | Python test |
|---|---|
| a tern canvas: R v1 is its code, R v2.0 its {cards} translation, SAS its SAS | `test_a_tern_canvas_r_v1_is_its_code_r_v2_its_cards_translation_sas_its_sas` |
| a canvas written with {cards}: R v2.0 is its code, R v1 and SAS those of its tern output | `test_a_canvas_written_with_cards_r_v2_is_its_code_r_v1_and_sas_those_of_its_tern_output` |
| other canvases: plain R is R v1; an empty canvas says so | `test_other_canvases_plain_r_is_r_v1_an_empty_canvas_says_so` |
| the deck on the page: the Code pane's three swipeable cards, written by R only while shown | `test_the_deck_on_the_page_the_code_panes_cards` |
| the highlighting: colour by package family, the lines that make the table marked | `test_the_highlighting_colour_by_package_family_the_lines_that_make_the_table_marked` |

## test-contract.R (10)

On: zeal.contract

| R test | Python test |
|---|---|
| minimal contract-compliant data passes validation | `test_minimal_contract_compliant_data_passes_validation` |
| a missing dataset is reported by name | `test_a_missing_dataset_is_reported_by_name` |
| missing columns are reported per dataset, all at once | `test_missing_columns_are_reported_per_dataset_all_at_once` |
| empty datasets and non-data.frames are rejected | `test_empty_datasets_and_non_data_frames_are_rejected` |
| ADSL must have one row per subject | `test_adsl_must_have_one_row_per_subject` |
| subjects missing from ADSL give a warning, not an error | `test_subjects_missing_from_adsl_give_a_warning_not_an_error` |
| extra datasets and extra columns are allowed | `test_extra_datasets_and_extra_columns_are_allowed` |
| contract columns include the join keys for every dataset | `test_contract_columns_include_the_join_keys_for_every_dataset` |
| missing default-selection values are listed in one warning | `test_missing_default_selection_values_are_listed_in_one_warning` |
| no warning when all default-selection values are present | `test_no_warning_when_all_default_selection_values_are_present` |

## test-data-pipeline.R (13)

On: zeal.pipeline: memory and disk caches, signatures

| R test | Python test |
|---|---|
| first load builds from the source, then memory, then disk cache | `test_first_load_builds_from_the_source_then_memory_then_disk_cache` |
| the default memory cache lives in the package, not the Global Environment | `test_the_default_memory_cache_lives_in_the_package_not_the_global_environment` |
| result carries datasets, metadata, source settings and signature | `test_result_carries_datasets_metadata_source_settings_and_signature` |
| refresh = TRUE rebuilds even with a valid cache | `test_refresh_true_rebuilds_even_with_a_valid_cache` |
| use_cache = FALSE neither reads nor writes caches | `test_use_cache_false_neither_reads_nor_writes_caches` |
| a corrupted cache file is ignored and rebuilt | `test_a_corrupted_cache_file_is_ignored_and_rebuilt` |
| a stale cache (different signature) is not used | `test_a_stale_cache_different_signature_is_not_used` |
| cache_global copies every dataset; clear_cache removes them | `test_cache_global_copies_every_dataset_clear_cache_removes_them` |
| the cache signature tracks code and data-source changes | `test_the_cache_signature_tracks_code_and_data_source_changes` |
| the code fingerprint covers the pipeline functions and is stable | `test_the_code_fingerprint_covers_the_pipeline_functions_and_is_stable` |
| the parquet signature changes when a file is added or modified | `test_the_parquet_signature_changes_when_a_file_is_added_or_modified` |
| synthetic source runs end-to-end through the pipeline | `test_synthetic_source_runs_end_to_end_through_the_pipeline` |
| parquet source runs end-to-end through the pipeline | `test_parquet_source_runs_end_to_end_through_the_pipeline` |

## test-data-source.R (12)

On: zeal.ingest (files), zeal.data_source (the Data dialog, uploads, ?data= keys), zeal.app.fast_ui

| R test | Python test |
|---|---|
| synthetic settings: N, seed and the generators' arguments | `test_synthetic_settings_n_seed_and_the_generators_arguments` |
| the files source reads csv, rds and xpt files named after their dataset | `test_the_files_source_reads_csv_parquet_and_xpt_files_named_after_their_dataset` |
| the files source says what is wrong: no folder, no files, two files of a dataset | `test_the_files_source_says_what_is_wrong` |
| the files source's signature follows the files | `test_the_files_sources_signature_follows_the_files` |
| the dialog's ways can be limited or turned off | `test_the_dialogs_ways_can_be_limited_or_turned_off` |
| the dialog's inputs become a data configuration | `test_the_dialogs_inputs_become_a_data_configuration` |
| the dialog's sample study becomes a study on the bundled or fresh patients | `test_the_dialogs_sample_study_becomes_a_study_on_the_bundled_or_fresh_patients` |
| uploaded files are kept in a folder of their own, under their names | `test_uploaded_files_are_kept_in_a_folder_of_their_own_under_their_names` |
| each session gets the app of its data (?data=...), else the default one | `test_each_session_gets_the_app_of_its_data_else_the_default_one` |
| the page is kept per data: ?data=... pages are served from memory too | `test_the_page_is_kept_per_data_data_pages_are_served_from_memory_too` |
| the data badge opens the dialog; the dialog offers the ways allowed | `test_the_data_badge_opens_the_dialog_the_dialog_offers_the_ways_allowed` |
| loading data in the dialog builds the app first, and keeps the disk cache | `test_loading_data_in_the_dialog_builds_the_app_first_and_keeps_the_disk_cache` |

## test-html-app.R (9)

On: zeal.offline (the page, its sources incl. sample studies), zeal_engine.js and zeal_standin.js (node) against Python

| R test | Python test |
|---|---|
| the payload: every source's columns, coded; the outputs with their three codes | `test_the_payload_every_sources_columns_coded` |
| the page is one self-contained file: fonts, data, frame, styles and scripts inside, nothing fetched | `test_the_page_is_one_self_contained_file` |
| every module of the page has its version: the app's own UI, or the page's | `test_every_module_of_the_menu_has_its_version_in_the_page` |
| the page's canvas and TLG Catalog: every template as blocks, what they gave, their code; the result where it could run | `test_the_pages_canvas_and_tlg_catalog` |
| the page's canvas without R: the code of any graph as R writes it; changed blocks not run | `test_the_pages_canvas_without_python_the_code_of_any_graph_as_python_and_r_write_it` |
| the page's engine computes the ARDs of {cards}, statistic by statistic, with the filters | `test_the_pages_engine_computes_the_ards_of_cards_statistic_by_statistic_with_the_filters` |
| the page's Kaplan-Meier curves: the numbers and medians of survival::survfit() | `test_the_pages_kaplan_meier_curves_the_numbers_and_medians` |
| the page's statistics (its exploratory modules): lm(), pt() and prcomp()'s numbers | `test_the_statistics_zeals_runtime_computes_ols_and_pt_numbers` |
| the pages drawn in the browser (the app and the page): a row of an ARD read back, the shared files | `test_a_row_of_an_ard_read_back_the_shared_files` |

## test-ingest.R (17)

On: zeal.ingest on four data scenarios (bundled, synthetic x2, parquet)

| R test | Python test |
|---|---|
| [%s] scenario builds without error | `test_scenario_builds_without_error` |
| [%s] raw data has every contract dataset and column | `test_raw_data_has_every_contract_dataset_and_column` |
| [%s] ingestion raised no contract or default-value warnings | `test_ingestion_raised_no_contract_or_default_value_warnings` |
| [%s] app default selections exist in the data | `test_app_default_selections_exist_in_the_data` |
| unknown data source is rejected | `test_unknown_data_source_is_rejected` |
| synthetic settings are completed with defaults and validated | `test_synthetic_settings_are_completed_with_defaults_and_validated` |
| an NA seed draws a random seed once and stores it for the session | `test_an_na_seed_draws_a_random_seed_once_and_stores_it_for_the_session` |
| synthetic data honours N and is reproducible for a given seed | `test_synthetic_data_honours_n_and_is_reproducible_for_a_given_seed` |
| different seeds give different synthetic data | `test_different_seeds_give_different_synthetic_data` |
| per-dataset arguments reach the generator | `test_per_dataset_arguments_reach_the_generator` |
| dataset names are derived from parquet file names | `test_dataset_names_are_derived_from_parquet_file_names` |
| only ADaM parquet files are picked up from the folder | `test_only_adam_parquet_files_are_picked_up_from_the_folder` |
| parquet folder problems give clear errors | `test_parquet_folder_problems_give_clear_errors` |
| parquet round trip preserves the data | `test_parquet_round_trip_preserves_the_data` |
| a parquet folder missing a required dataset fails the contract | `test_a_parquet_folder_missing_a_required_dataset_fails_the_contract` |
| extra parquet datasets are reported and ignored | `test_extra_parquet_datasets_are_reported_and_ignored` |
| a missing arrow package gives install instructions | `test_a_missing_arrow_package_gives_install_instructions` |

## test-look.R (25)

On: Zeal's look: tokens (zeal.theme), assets, header, options, icons, licence

| R test | Python test |
|---|---|
| all static assets are installed | `test_all_static_assets_are_installed` |
| fonts are real WOFF2 files and nothing loads from other servers | `test_fonts_are_real_woff2_files_and_nothing_loads_from_other_servers` |
| light and dark palettes define the instrument tokens and Bootstrap's colours | `test_light_and_dark_palettes_define_the_tokens` |
| the interactive layer and the TLG pages are styled; drawing stays cheap | `test_the_interactive_layer_is_styled_drawing_stays_cheap` |
| the script is self-contained and wires every feature | `test_the_scripts_are_self_contained_and_wire_every_feature` |
| teal's report, code, snapshot and filter buttons go inside the module's box | `test_the_results_tools_are_in_the_results_pane` |
| favicon is an inlined PNG (no request to an external server) | `test_the_favicon_is_zeals_mark_served_by_the_host` |
| look-and-feel options are validated | `test_look_and_feel_options_are_validated` |
| the head script carries the colour mode and applies dark mode early | `test_the_head_script_carries_the_colour_mode_and_applies_dark_mode_early` |
| header: brand, breadcrumb, command button, status, switches and the asset dependency | `test_header_brand_views_status_switches` |
| the module index lists every module with its path and kind, and every TLG output | `test_the_module_index_lists_every_module_with_its_path_and_kind_and_every_tlg_output` |
| module kinds follow the label | `test_module_kinds_follow_the_label` |
| Why ARD: the story, for the stubborn (R/story.R, pages.js) | `test_why_ard_the_code_pane_says_what_each_version_is` |
| the menu of the app as labels, and the Visualizations module (drawn in the browser) | `test_the_menu_of_the_app_as_labels_and_the_board_drawn_in_the_browser` |
| the plain header (style = FALSE) has no Gen 4 assets | `test_a_page_loads_only_what_it_uses` |
| the footer credits teal, the TLG Catalog and the templates | `test_credits_the_fonts_the_tlg_catalog_and_the_templates` |
| the data status describes every source | `test_the_data_status_describes_every_source` |
| plot theme arguments are valid ggplot2 theme settings and render | `test_plot_themes_render` |
| teal.ggplot2_args: caption always, refinements only with the Gen 4 style | `test_plot_labels_are_drawn` |
| app options: set when unset or ours, never override the user's | `test_options_defaults_come_from_the_environment_never_override_the_users` |
| module theme arguments are only added where the module supports them | `test_block_arguments_are_only_those_the_function_has` |
| a deprecated theme argument falls back to the module default, silently | `test_an_unset_option_falls_back_to_its_default_silently` |
| icons: 16 px line icons drawn in the text colour | `test_icons_16_px_line_icons_drawn_in_the_text_colour` |
| the module's title row joins teal's Module / Report bar (the menus never go into a module); the tools are icons | `test_the_toolbars_tools_are_icons_with_names` |
| the kit: junk out, the MIT license, teal modules, the look, the web pages; a dry run writes nothing | `test_the_package_mit_license_no_r_no_junk` |

## test-preprocess.R (15)

On: zeal.preprocess on four data scenarios

| R test | Python test |
|---|---|
| [%s] output has exactly the datasets the app expects | `test_output_has_exactly_the_datasets_the_app_expects` |
| [%s] pre-processing raised no warnings | `test_pre_processing_raised_no_warnings` |
| [%s] ADSL: one row per subject, AGEGR1 consistent with AGE, no character columns | `test_adsl_one_row_per_subject_agegr1_consistent_with_age_no_character_columns` |
| [%s] ADSL: column labels survive pre-processing | `test_adsl_column_labels_survive_pre_processing` |
| [%s] ADRS unchanged; no efficacy subset any more | `test_adrs_unchanged_no_efficacy_subset_any_more` |
| [%s] ADLBPCA: one row per subject, one column per lab x visit | `test_adlbpca_one_row_per_subject_one_column_per_lab_x_visit` |
| [%s] ADQS: only the 3 post-baseline analysis visits | `test_adqs_only_the_3_post_baseline_analysis_visits` |
| [%s] ADAETTE: event flags and counts follow the template rules | `test_adaette_event_flags_and_counts_follow_the_template_rules` |
| [%s] ADEX: overall parameters only, simulated TDURD is valid and reproducible | `test_adex_overall_parameters_only_simulated_tdurd_is_valid_and_reproducible` |
| [%s] ADVS: abnormality grades collapsed, on-treatment flag derived | `test_advs_abnormality_grades_collapsed_on_treatment_flag_derived` |
| [%s] ADCM: CMSEQ is an integer sequence | `test_adcm_cmseq_is_an_integer_sequence` |
| [%s] ADAE: flags match their source columns | `test_adae_flags_match_their_source_columns` |
| [%s] ADAE: names replace codes without merging or losing records | `test_adae_names_replace_codes_without_merging_or_losing_records` |
| [%s] all analysis datasets only contain ADSL subjects | `test_all_analysis_datasets_only_contain_adsl_subjects` |
| [%s] pre-processing is deterministic | `test_pre_processing_is_deterministic` |

## test-sas.R (7)

On: zeal.codegen.sas

| R test | Python test |
|---|---|
| R expressions become SAS expressions | `test_r_expressions_become_sas_expressions` |
| new columns: conditions, case_when and cut | `test_new_columns_conditions_case_when_and_cut` |
| data steps: filter, mutate, select, order, count, joins | `test_data_steps_filter_mutate_select_order_count_joins` |
| tables: columns, the total column, row groups and their counts | `test_tables_columns_the_total_column_row_groups_and_their_counts` |
| listings, plots and survival curves | `test_listings_plots_and_survival_curves` |
| what has no SAS equivalent is a TODO with its R code, never dropped | `test_what_has_no_sas_equivalent_is_a_todo_with_its_r_code_never_dropped` |
| every template translates without failing | `test_every_template_translates_without_failing` |

## test-speed.R (4)

On: zeal.app (page cache, app key), zeal.pipeline.clear_cache

| R test | Python test |
|---|---|
| the page is built once for plain requests, always for requests with a query | `test_the_page_is_built_once_for_plain_requests_always_for_requests_with_a_query` |
| the app cache key follows the settings and can be switched off | `test_the_app_cache_key_follows_the_settings_and_can_be_switched_off` |
| the TLG Catalog registry is built once per session | `test_the_tlg_catalog_registry_is_built_once_per_session` |
| clearing the cache also forgets the app | `test_clearing_the_cache_also_forgets_the_app` |

## test-studies.R (5)

On: zeal.studies: the six sample studies

| R test | Python test |
|---|---|
| six sample studies, one per disease area, each fully described | `test_six_sample_studies_one_per_disease_area_each_fully_described` |
| study settings are completed and checked | `test_study_settings_are_completed_and_checked` |
| every study reshapes the patients: arms, population, countries, variables, events, disposition | `test_every_study_reshapes_the_patients` |
| designed effects show; no effects: the arms differ by chance only; reproducible, RNG untouched | `test_designed_effects_show_no_effects_reproducible_rng_untouched` |
| the pipeline builds a sample study, without touching the disk cache of the app's data | `test_the_pipeline_builds_a_sample_study_without_touching_the_disk_cache` |

## test-teal-data.R (6)

On: zeal.appdata: datasets, join keys, reproducible Python code

| R test | Python test |
|---|---|
| build_data returns teal_data with every dataset | `test_build_data_returns_the_data_object_with_every_dataset` |
| join keys: every dataset is a child of ADSL (incl. the derived ADLBPCA) | `test_join_keys_every_dataset_is_a_child_of_adsl_incl_the_derived_adlbpca` |
| primary keys of the derived and subject-level datasets are unique in the data | `test_primary_keys_of_the_derived_and_subject_level_datasets_are_unique_in_the_data` |
| reproducible code: safe package order, resolved source settings | `test_reproducible_code_safe_package_order_resolved_source_settings` |
| the 'Show R code' output reproduces the app's data in a fresh environment | `test_the_show_code_output_reproduces_the_apps_data_in_a_fresh_environment` |
| data errors surface with their real message (not as a join_keys error) | `test_data_errors_surface_with_their_real_message_not_as_a_join_keys_error` |

## test-tlg-catalog.R (17)

On: zeal.tlg.library, the catalog page, zeal.ard (coverage, ARD Ready), the cardinal catalog

| R test | Python test |
|---|---|
| registry: unique ids, valid fields, every topic has outputs | `test_registry_unique_ids_valid_fields_every_topic_has_outputs` |
| every output's code parses and creates `result` | `test_every_outputs_code_parses_and_creates_result` |
| outputs only use app datasets or declared example datasets | `test_outputs_only_use_app_datasets_or_declared_example_datasets` |
| catalog links point to the stable TLG Catalog | `test_catalog_links_point_to_the_stable_tlg_catalog` |
| the page lists every output once, grouped by topic, tables first in each topic | `test_the_page_lists_every_output_once_grouped_by_topic_tables_first_in_each_topic` |
| the TLG Catalog is one module (a single menu entry), using app datasets only | `test_the_tlg_catalog_is_one_module_using_app_datasets_only` |
| output kinds are recognised | `test_output_kinds_are_recognised` |
| tlg_example_data() keeps the patients of adsl | `test_tlg_example_data_keeps_the_patients_of_adsl` |
| a catalog page serves the selected output and its code | `test_a_catalog_page_serves_the_selected_output_and_its_code` |
| the output's box has the slot of teal's buttons; the ARD chip says how complete it is | `test_the_outputs_box_has_its_tools_the_ard_chip_says_how_complete_it_is` |
| every catalog output renders on the bundled data | `test_every_catalog_output_renders_on_the_bundled_data` |
| ARD Ready: the templates with a native version, and only them, get the badge | `test_ard_ready_the_templates_with_a_native_version_and_only_them_get_the_badge` |
| every template has a status on the way to the ARD | `test_every_template_has_a_status_on_the_way_to_the_ard` |
| the cardinal catalog: FDA and Roche templates with full offline specifications | `test_the_cardinal_catalog_fda_and_roche_templates_with_full_offline_specifications` |
| with cardinal installed, its catalog comes from the package | `test_the_cardinal_catalog_comes_from_zeals_library` |
| Learn ARD: the dashboard, its inspector's data, the cheat sheet | `test_the_ard_of_an_output_its_rows_its_sentence_its_export` |
| one output as a module of its own (the efficacy modules): its page, without the list | `test_one_output_as_a_module_of_its_own` |
