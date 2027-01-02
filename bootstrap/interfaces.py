"""Allowed cross-module reads. The seed receives typed signatures from the providers.
Group order only breaks ties in the legacy ABI layout. No wildcard imports.
"""

RUNTIME = {"cast_big", "cast_i64", "cast_u64", "len_bytes", "os", "pa_jobs"}

IMPORTS = {
    "facts": {
    },
    "asm": {
        "facts": (
            "C_SYSV_MEMORY RT_DYNAMIC_BYTES RT_FRAME_CFA RT_FRAME_N RT_FRAME_PREV RT_FRAME_SCAN_BASE "
            "RT_FRAME_SCAN_MASK RT_FRAME_SCAN_ONLY RT_FRAME_SCAN_WORDS RT_FRAME_SLOTS RT_FRAME_UNKNOWN "
            "RT_LIST_DATA_OFFSET RT_MASK_BITS RT_RC_BYTES RT_RC_RC_OFFSET RT_WORD_BYTES "
            "RUNTIME_ABI RuntimeEntry runtime_entry runtime_check_call "
            "BaseSymbols ClassLayout "
            "EXC_TYPE_NAMES EmissionPolicy FrameFacts InlineFacts LoweringFacts ModuleIdentity "
            "NAT_IR_TYS boxed_optional common_heap_shape extern_global_name generator_elem_ty idx_in_list "
            "source_heap_shape tuple_shape ty_elem_size ty_func_parts ty_union_domain "
            "type_split_args type_trim typing_alias_heap u_utf8 "
            "check_frame_facts check_inline_facts"
        ),
        "parser": (
            "RELATIONS relation_ir"
        ),
        "runtime": (
            "cast_big"
        ),
    },
    "lower": {
        "desugar": (
            "empty_node expand_dc_list mk_bin mk_call mk_name node_class"
        ),
        "facts": (
            "runtime_entry runtime_check_call "
            "BaseSymbols BindingIndex BindingScope C_SYSV_MEMORY CDeclaration CDeclarations CField CLayout ClassLayout "
            "EXC_TYPE_NAMES EmissionPolicy FrameFacts FunctionFacts FunctionInfo "
            "IROperands operand_args "
            "LowerOptions LoweringFacts ModuleIdentity NAT_IR_TYS ParameterEvidence SP_CLS_TY "
            "SP_POPEN_TY SemanticModel TYPING_ALIASES async_prim_heap boxed_optional extern_global_name "
            "generator_elem_ty idx_in_list source_heap_shape tuple_shape ty_elem_size "
            "ty_func_parts ty_union_domain ty_union_split type_split_args type_trim "
            "typing_alias_heap u_utf8 "
            "frame_record_vreg_traits check_frame_facts"
        ),
        "parser": (
            "ArgRec Group Lexer Node RELATIONS Tok add_group format_params make_arg new_node "
            "one_group parse_source quote_bytes quote_str read_source reflected_kind "
            "relation_kind relation_token"
        ),
        "runtime": (
            "cast_big cast_i64 cast_u64 len_bytes os"
        ),
    },
    "ir": {
        "facts": (
            "RuntimeEntry runtime_entry runtime_check_call "
            "FrameFacts IROperands InlineFacts LoweringFacts decode_operands operand_args operand_registers"
        ),
        "parser": (
            "RELATIONS"
        ),
        "runtime": ("cast_big"),
    },
    "opt": {
        "facts": (
            "RUNTIME_ABI runtime_entry "
            "InlineFacts inl_unk_fix inline_copy_vreg type_split_args append_inline_slot "
            "idx_bptr_kind idx_is_list_or_tuple"
        ),
        "ir": (
            "AnalysisManager FlowFacts IRCallGraph ir_analysis_manager ir_function_analyses ir_dominators ir_dominates ir_normal_cfg "
            "ir_idoms "
            "ir_add_latch ir_promote_scalars ir_replace_local_tuples IROwnership REF_IMMORTAL REF_OWNED ir_definition_ownership "
            "FunctionAnalyses IRBlock IRFunc IRInst IRModule IRParam IR_BIN_INT_OPS "
            "IR_TERMINATORS OptStats SlotEffects IRUseDef ir_append_block ir_emit_text ir_find_char "
            "ir_find_sub ir_func_has_handlers ir_func_is_generator "
            "IR_EFFECT_WRITE IR_EFFECT_UNKNOWN_CALL ir_func_vreg_count ir_inst_bb_targets ir_inst_clone "
            "ir_inst_rebuild ir_inst_set ir_minus_list ir_op_in "
            "ir_make ir_reset_inst ir_void_runtime "
            "ir_set_branch ir_set_jump ir_set_number "
            "ir_emit_file "
            "ir_parse_int_text ir_parse_text ir_replace_blocks ir_split_top_commas "
            "ir_stats_text ir_strip ir_zero_list verify_stage_ir "
            "MemoryAccess MemoryLocation MemorySSA ir_memory_ssa ir_memory_inst_effect mem_slot_location MEM_EFFECT_READ "
            "mem_heap_field_location ir_memory_ssa_with_effects "
            "IRCallEffects ir_call_effects ir_call_preserves_slots"
        ),
        "parser": (
            "relation_ir"
        ),
        "runtime": (
            "os"
        ),
    },
    "arm": {
        "asm": (
            "TargetABI classify_args_abi f64_bits"
        ),
        "facts": (
            "u_utf8"
        ),
        "ir": (
            "IRFunc IRInst IRModule ir_func_vreg_count ir_inst_bb_targets "
            "ir_scalarize_local_tuples verify_pass_ir"
        ),
    },
    "pc": {
        "arm": (
            "arm_emit_module"
        ),
        "asm": (
            "Block EmitState Func Inst Module OutputPlan Param Src TARGET_SYSV TARGET_WIN64 "
            "TargetSpec analyze_func apply_gen_meta asm_escape bin_kind bind_output_plan "
            "bind_output_plan_target build_class_meta cmp_kind emit_body_span emit_debug_span "
            "emit_eh_rows emit_module emit_module_head emit_module_tail f64_bits fail "
            "mangle_component mark_env_funcs module_has_big module_has_unknown_vreg "
            "new_state_for_plan normalize_target_name parse_block_ref parse_ir parse_ir_source "
            "parse_params parse_string_line parse_vreg read_ir_text strip_comma "
            "strip_end tags_on target_bind_facts target_names_text target_spec un_kind"
        ),
        "desugar": (
            "desugar_module node_class"
        ),
        "facts": (
            "EmissionPolicy InlineFacts IROperands LowerOptions LoweringFacts ModuleIdentity u_utf8"
        ),
        "ir": (
            "IR_ALL_OPS IRBlock IRClass IRFunc IRGlobal IRInst IRModule IRParam IRString ir_apply_opt_meta "
            "ir_collect_origins ir_emit_text ir_inst_render ir_parse_text "
            "ir_func_succs ir_func_preds ir_dominators ir_dominates "
            "ir_set_number ir_reset_inst ir_inst_rebuild verify_pass_ir "
            "verify_stage_ir"
        ),
        "lower": (
            "BBlk CABI_GLUE PyImportContext pymod_lookup_source Env IrFn IrMod Rec cabi_scan const_kind dump_ir "
            "emit_selected_bodies grp head_args leaf_name lower_body_lanes lower_finish_module lower_publish_bodies "
            "lower_pack_ints lower_prepare_module lower_read_overrides lower_packet_blocks lower_unpack_ints "
            "maybe_grp pool_pub_len rec_sync str_const_value tt_env u_mul64 unsup vt_isolated"
        ),
        "opt": (
            "OptOptions opt_cli_parse opt_report opt_run_module opt_pipe_plan opt_pipeline_plan "
            "gvn_function_effects"
        ),
        "parser": (
            "dump_node "
            "ArgRec Group Lexer Node Parser Tok add_group make_arg new_node parse_source read_source"
        ),
        "runtime": (
            "pa_jobs"
        ),
    },
}
