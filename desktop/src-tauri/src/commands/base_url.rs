use std::net::{SocketAddr, TcpListener, TcpStream};
use std::time::Duration;
use tauri::State;

pub struct SidecarPort(pub u16);

pub fn compose_base_url(port: u16) -> String {
    format!("http://127.0.0.1:{port}/api")
}

#[tauri::command]
pub fn get_sidecar_base_url(port: State<'_, SidecarPort>) -> String {
    compose_base_url(port.inner().0)
}

pub fn can_connect_to_local_port(port: u16) -> bool {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&address, Duration::from_millis(350)).is_ok()
}

pub fn find_available_local_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .map_err(|error| format!("Failed to reserve a local sidecar port: {error}"))?;
    let port = listener
        .local_addr()
        .map_err(|error| format!("Failed to read reserved sidecar port: {error}"))?
        .port();
    drop(listener);
    Ok(port)
}

#[tauri::command]
pub fn is_sidecar_port_open(port: State<'_, SidecarPort>) -> bool {
    can_connect_to_local_port(port.inner().0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn returns_localhost_with_port_from_state() {
        let url = compose_base_url(8123);
        assert_eq!(url, "http://127.0.0.1:8123/api");
    }

    #[test]
    fn closed_ephemeral_port_reports_false() {
        assert!(!can_connect_to_local_port(9));
    }

    #[test]
    fn finds_available_loopback_port() {
        let port = find_available_local_port().expect("available port");
        assert!(port > 0);
    }
}
