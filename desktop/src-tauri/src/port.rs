use std::net::{Ipv4Addr, SocketAddrV4, TcpListener};

use serde_json::Value;

/// Ports after the base that are tried before falling back to an ephemeral one.
const FALLBACK_RANGE: u16 = 50;

/// The port the backend should listen on, and whether it differs from the one
/// it used last time.
///
/// The editor is served from `http://127.0.0.1:<port>`, and the webview keeps
/// local storage (drafts, preferences, the cloud sign-in) per origin, so the
/// port must stay the same across launches: the stored port when it is free,
/// else `base`, else the first free port after it, else any free port.
pub fn choose_port(stored: Option<u16>, base: u16) -> std::io::Result<(u16, bool)> {
    choose_port_with(stored, base, is_port_free, ephemeral_port)
}

/// [`choose_port`] with the availability check and the ephemeral fallback
/// passed in, so every branch can be tested without holding real ports.
pub fn choose_port_with(
    stored: Option<u16>,
    base: u16,
    is_free: impl Fn(u16) -> bool,
    ephemeral: impl FnOnce() -> std::io::Result<u16>,
) -> std::io::Result<(u16, bool)> {
    let changed = |port: u16| (port, stored.is_some_and(|s| s != port));
    if let Some(port) = stored.filter(|&p| is_free(p)) {
        return Ok(changed(port));
    }
    let last = base.saturating_add(FALLBACK_RANGE);
    if let Some(port) = (base..=last).filter(|&p| p > 0).find(|&p| is_free(p)) {
        return Ok(changed(port));
    }
    ephemeral().map(changed)
}

/// A stored port, if the settings value is one this launch mode may use.
/// Anything below `min` is ignored: under WSL low ports are not forwarded.
pub fn stored_port(value: &Value, min: u16) -> Option<u16> {
    value
        .as_u64()
        .and_then(|n| u16::try_from(n).ok())
        .filter(|&port| port > 0 && port >= min)
}

/// True when `port` can be bound on 127.0.0.1 right now.
pub fn is_port_free(port: u16) -> bool {
    TcpListener::bind(SocketAddrV4::new(Ipv4Addr::LOCALHOST, port)).is_ok()
}

fn ephemeral_port() -> std::io::Result<u16> {
    let listener = TcpListener::bind(SocketAddrV4::new(Ipv4Addr::LOCALHOST, 0))?;
    Ok(listener.local_addr()?.port())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn never() -> std::io::Result<u16> {
        panic!("the ephemeral fallback must not be used here")
    }

    #[test]
    fn a_free_stored_port_is_kept() {
        let got = choose_port_with(Some(8190), 8188, |_| true, never).unwrap();
        assert_eq!(got, (8190, false));
    }

    #[test]
    fn a_taken_stored_port_falls_back_to_the_base_and_reports_the_change() {
        let got = choose_port_with(Some(8190), 8188, |p| p != 8190, never).unwrap();
        assert_eq!(got, (8188, true));
    }

    #[test]
    fn the_first_launch_takes_the_base_without_calling_it_a_change() {
        // Existing users had 8188 whenever it was free; they keep it.
        assert_eq!(choose_port_with(None, 8188, |_| true, never).unwrap(), (8188, false));
    }

    #[test]
    fn a_taken_base_moves_to_the_next_free_port_in_the_range() {
        let got = choose_port_with(None, 8188, |p| p >= 8191, never).unwrap();
        assert_eq!(got, (8191, false));
        let got = choose_port_with(Some(8188), 8188, |p| p == 8238, never).unwrap();
        assert_eq!(got, (8238, true), "the range ends at base + 50");
    }

    #[test]
    fn an_exhausted_range_takes_an_ephemeral_port() {
        let got = choose_port_with(Some(8200), 8188, |p| p > 8238, || Ok(51234)).unwrap();
        assert_eq!(got, (51234, true));
        let got = choose_port_with(None, 8188, |_| false, || Ok(51234)).unwrap();
        assert_eq!(got, (51234, false));
    }

    #[test]
    fn the_range_does_not_overflow_at_the_top() {
        let got = choose_port_with(None, 65530, |p| p == 65535, never).unwrap();
        assert_eq!(got, (65535, false));
    }

    #[test]
    fn a_stored_port_must_be_a_usable_number() {
        assert_eq!(stored_port(&json!(8188), 8188), Some(8188));
        assert_eq!(stored_port(&json!(51234), 8300), Some(51234));
        assert_eq!(stored_port(&json!(8188), 8300), None, "below the WSL minimum");
        assert_eq!(stored_port(&json!(0), 0), None);
        assert_eq!(stored_port(&json!(70000), 8188), None);
        assert_eq!(stored_port(&json!(-1), 8188), None);
        assert_eq!(stored_port(&json!("8188"), 8188), None);
        assert_eq!(stored_port(&Value::Null, 8188), None);
    }

    #[test]
    fn a_port_held_by_another_program_is_not_chosen() {
        let held = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let taken = held.local_addr().unwrap().port();
        assert!(!is_port_free(taken));
        let (port, changed) = choose_port(Some(taken), taken).unwrap();
        assert_ne!(port, taken);
        assert!(changed);
        assert!(is_port_free(port));
    }
}
