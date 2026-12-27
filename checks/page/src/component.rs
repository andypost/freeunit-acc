//! The `wasi:http` side: body in, JSON out.

use std::io::{Read, Write};

use wasi::exports::http::incoming_handler::Guest;
use wasi::http::types::{
    Fields, IncomingRequest, Method, OutgoingBody, OutgoingResponse, ResponseOutparam,
};

use crate::rules;

/// A page above this is not read to its end.
const PAGE_MAX: u64 = 1024 * 1024;

struct Check;

impl Guest for Check {
    fn handle(request: IncomingRequest, out: ResponseOutparam) {
        let (status, text) = answer(request);
        let headers = Fields::from_list(&[(
            "content-type".to_string(),
            b"application/json".to_vec(),
        )])
        .expect("a valid header");
        let response = OutgoingResponse::new(headers);
        response.set_status_code(status).expect("a valid status");
        let body = response.body().expect("the first call");
        ResponseOutparam::set(out, Ok(response));
        let mut stream = body.write().expect("the first call");
        // An error here means that the client is gone.
        let _ = stream.write_all(text.as_bytes());
        drop(stream);
        let _ = OutgoingBody::finish(body, None);
    }
}

fn answer(request: IncomingRequest) -> (u16, String) {
    if !matches!(request.method(), Method::Post) {
        return (405, r#"{"error":"POST a page"}"#.to_string());
    }
    let mut page = Vec::new();
    let body = request.consume().expect("the first call");
    let stream = body.stream().expect("the first call");
    if stream.take(PAGE_MAX + 1).read_to_end(&mut page).is_err() {
        return (400, r#"{"error":"the page did not arrive"}"#.to_string());
    }
    if page.len() as u64 > PAGE_MAX {
        return (413, r#"{"error":"the page is too large"}"#.to_string());
    }
    (200, rules::json(&page))
}

wasi::http::proxy::export!(Check);
