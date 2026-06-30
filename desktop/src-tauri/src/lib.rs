mod commands;
pub mod dto;
pub mod pii_core;
pub mod telemetry;

use commands::base_url::{
    find_available_local_port, get_sidecar_base_url, is_sidecar_port_open, SidecarPort,
};
use commands::core_mode::cloak_core_mode;
use commands::license::{access_status, activate_license, license_status, trial_status};
use commands::ipc::{
    ask_stream, extract, generate_image, generate_music, generate_video, get_audit, get_chips,
    get_classification, get_confidence, get_ledger, get_pdf, get_pdf_variant, get_reveal,
    list_canvas, list_models, mark_pii, mark_pii_rect, preview_document, read_canvas_artifact,
    replace, run_studio_action, save_docx_edit, save_pdf_edit, save_xlsx_edit, synthesize,
    unmark_pii, unmark_pii_rect, upload_document, write_canvas_base64, write_canvas_text,
};
use commands::pi_terminal::{
    pi_proxy_status, pty_kill, pty_open, pty_resize, pty_write, start_pi_proxy, stop_pi_proxy,
    PiProxy, PtySession,
};
use commands::provider_tools::check_provider_tools;
use commands::secrets::{clear_provider_key, has_provider_key, set_provider_key};
use commands::sidecar::{ensure_sidecar_running, stop_managed_sidecar, ManagedSidecar};
use commands::updater::check_for_updates;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let sidecar_port = find_available_local_port().unwrap_or(8765);

    tauri::Builder::default()
        // Updater plugin (R3 / ADR-0006). Endpoint + pubkey live in
        // tauri.conf.json under `plugins.updater`. Signature
        // verification failure causes the plugin to refuse the update;
        // we surface that via the Sentry sanitiser (ADR-0008) once R4
        // wires the reporter.
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(SidecarPort(sidecar_port))
        .manage(ManagedSidecar::new())
        .manage(PiProxy::new())
        .manage(PtySession::new())
        .invoke_handler(tauri::generate_handler![
            ensure_sidecar_running,
            get_sidecar_base_url,
            is_sidecar_port_open,
            check_provider_tools,
            stop_managed_sidecar,
            list_models,
            get_audit,
            get_classification,
            get_confidence,
            get_ledger,
            get_reveal,
            extract,
            replace,
            synthesize,
            list_canvas,
            write_canvas_text,
            write_canvas_base64,
            get_chips,
            mark_pii,
            mark_pii_rect,
            unmark_pii,
            unmark_pii_rect,
            generate_image,
            generate_music,
            generate_video,
            save_xlsx_edit,
            save_docx_edit,
            save_pdf_edit,
            run_studio_action,
            upload_document,
            preview_document,
            ask_stream,
            get_pdf,
            read_canvas_artifact,
            get_pdf_variant,
            cloak_core_mode,
            check_for_updates,
            start_pi_proxy,
            stop_pi_proxy,
            pi_proxy_status,
            pty_open,
            pty_write,
            pty_resize,
            pty_kill,
            set_provider_key,
            clear_provider_key,
            has_provider_key,
            trial_status,
            license_status,
            access_status,
            activate_license
        ])
        .run(tauri::generate_context!())
        .expect("error while running Tauri application");
}
