//! The rules, without any WASI import, so that they are tested on the host.
//!
//! This is a scan of the tags, not an HTML parser.  It is made for the plain
//! pages of the town.  It does not see what a script or a style changes.

/// Some networks cut a connection after about 16 KB.
pub const SIZE_MAX: usize = 16 * 1024;

struct Tag {
    name: String,
    attributes: Vec<(String, String)>,
}

impl Tag {
    fn get(&self, name: &str) -> Option<&str> {
        self.attributes
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, value)| value.as_str())
    }

    fn filled(&self, name: &str) -> bool {
        self.get(name).is_some_and(|value| !value.trim().is_empty())
    }
}

/// The opening tags of a page, its title and the text that a reader gets.
#[derive(Default)]
struct Page {
    tags: Vec<Tag>,
    title: String,
    text: String,
}

/// Elements whose content is not a part of the page for a reader.
const HIDDEN: [&str; 4] = ["script", "style", "template", "noscript"];

fn scan(page: &str) -> Page {
    let mut found = Page::default();
    let mut rest = page;
    while let Some(start) = rest.find('<') {
        found.text.push_str(&rest[..start]);
        rest = &rest[start..];
        if let Some(comment) = rest.strip_prefix("<!--") {
            rest = comment.find("-->").map_or("", |end| &comment[end + 3..]);
            continue;
        }
        let next = rest[1..].chars().next();
        if !next.is_some_and(|c| c.is_ascii_alphabetic() || c == '/' || c == '!') {
            found.text.push('<');
            rest = &rest[1..];
            continue;
        }
        let end = tag_end(rest);
        let inside = rest[1..end].trim_end_matches('>');
        rest = &rest[end..];
        found.text.push(' ');
        if !next.is_some_and(|c| c.is_ascii_alphabetic()) {
            continue;
        }
        let tag = tag(inside);
        if tag.name == "title" || HIDDEN.contains(&tag.name.as_str()) {
            let close = close(rest, &tag.name);
            if tag.name == "title" && found.title.is_empty() {
                found.title = rest[..close].trim().to_string();
            }
            rest = &rest[close..];
        }
        found.tags.push(tag);
    }
    found.text.push_str(rest);
    found
}

/// The position after the `>` of a tag; a `>` in quotes does not end it.
fn tag_end(text: &str) -> usize {
    let mut quote = None;
    let mut value = false; // a quote opens a value only after "="
    for (i, c) in text.char_indices() {
        match quote {
            Some(q) if c == q => quote = None,
            Some(_) => {}
            None if c == '>' => return i + 1,
            None if value && (c == '"' || c == '\'') => quote = Some(c),
            None => {}
        }
        if !c.is_whitespace() {
            value = c == '=';
        }
    }
    text.len()
}

/// The start of `</name`, or the end of the text.
fn close(text: &str, name: &str) -> usize {
    let wanted = format!("</{name}");
    text.to_ascii_lowercase().find(&wanted).unwrap_or(text.len())
}

fn tag(inside: &str) -> Tag {
    let space = |c: char| c.is_whitespace() || c == '/';
    let end = inside.find(space).unwrap_or(inside.len());
    let mut attributes = Vec::new();
    let mut rest = inside[end..].trim_start_matches(space);
    while !rest.is_empty() {
        // The first character is a part of the name, whatever it is.
        let first = rest.chars().next().map_or(0, char::len_utf8);
        let end = rest[first..]
            .find(|c: char| space(c) || c == '=')
            .map_or(rest.len(), |i| first + i);
        let name = rest[..end].to_ascii_lowercase();
        rest = rest[end..].trim_start();
        let mut value = "";
        if let Some(after) = rest.strip_prefix('=') {
            let after = after.trim_start();
            let quote = after.chars().next().filter(|&c| c == '"' || c == '\'');
            let (text, stop) = match quote {
                Some(q) => (&after[1..], after[1..].find(q)),
                None => (after, after.find(char::is_whitespace)),
            };
            let stop = stop.unwrap_or(text.len());
            value = &text[..stop];
            rest = text[stop..].trim_start_matches(['"', '\'']);
        }
        attributes.push((name, value.to_string()));
        rest = rest.trim_start_matches(space);
    }
    Tag {
        name: inside[..end].to_ascii_lowercase(),
        attributes,
    }
}

/// Every rule: its id, what it asks for, and whether the page keeps it.
pub fn check(bytes: &[u8]) -> Vec<(&'static str, &'static str, bool)> {
    let text = String::from_utf8_lossy(bytes);
    let page = scan(&text);
    let count = |name: &str| page.tags.iter().filter(|t| t.name == name).count();
    let every = |name: &str, rule: &dyn Fn(&Tag) -> bool| {
        page.tags.iter().filter(|t| t.name == name).all(rule)
    };
    vec![
        ("size", "at most 16 KB", bytes.len() <= SIZE_MAX),
        ("utf8", "valid UTF-8", std::str::from_utf8(bytes).is_ok()),
        ("lang", "html has a language", count("html") > 0 && every("html", &|t| t.filled("lang"))),
        ("title", "has a title", !page.title.is_empty()),
        ("h1", "exactly one h1", count("h1") == 1),
        ("main", "exactly one main", count("main") == 1),
        ("alt", "every img has alt", every("img", &|t| t.get("alt").is_some())),
        ("text", "has text without scripts", page.text.chars().any(char::is_alphanumeric)),
    ]
}

/// The verdict.  It holds only constant texts and numbers, nothing of the page.
pub fn json(bytes: &[u8]) -> String {
    let rules = check(bytes);
    let ok = rules.iter().all(|r| r.2);
    let list: Vec<String> = rules
        .iter()
        .map(|(id, text, ok)| format!(r#"{{"id":"{id}","text":"{text}","ok":{ok}}}"#))
        .collect();
    format!(
        r#"{{"format":"fu-check/1","ok":{ok},"bytes":{},"rules":[{}]}}"#,
        bytes.len(),
        list.join(",")
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    const GOOD: &str = "<!doctype html><html lang=en><head><title>Desk</title></head>\
        <body><main><h1>Desk</h1><p>Hello</p><img src=a.png alt=''></main></body></html>";

    fn broken(page: &str) -> Vec<&'static str> {
        check(page.as_bytes()).into_iter().filter(|r| !r.2).map(|r| r.0).collect()
    }

    #[test]
    fn a_plain_page_keeps_every_rule() {
        assert_eq!(broken(GOOD), Vec::<&str>::new());
        assert!(json(GOOD.as_bytes()).starts_with(r#"{"format":"fu-check/1","ok":true,"#));
    }

    #[test]
    fn each_rule_can_fail() {
        for (from, to, rule) in [
            ("lang=en", "lang=''", "lang"),
            ("<title>Desk", "<title> ", "title"),
            ("<h1>Desk</h1>", "", "h1"),
            ("<p>", "<h1>Two</h1><p>", "h1"),
            ("main>", "div>", "main"),
            (" alt=''", "", "alt"),
        ] {
            assert_eq!(broken(&GOOD.replace(from, to)), [rule], "{to}");
        }
        assert_eq!(broken(&GOOD.replace("Hello", &"a".repeat(SIZE_MAX))), ["size"]);
        let empty = "<html lang=en><title>T</title><main><h1></h1></main><script>text</script>";
        assert_eq!(broken(empty), ["text"]);
        let mut bytes = GOOD.as_bytes().to_vec();
        bytes.push(0xff);
        assert!(check(&bytes).iter().any(|r| r.0 == "utf8" && !r.2));
    }

    #[test]
    fn the_limit_is_exact() {
        let page = GOOD.replace("Hello", &"a".repeat(SIZE_MAX - GOOD.len() + 5));
        assert_eq!(page.len(), SIZE_MAX);
        assert_eq!(broken(&page), Vec::<&str>::new());
    }

    #[test]
    fn tags_in_comments_scripts_and_values_do_not_count() {
        for extra in [
            "<!-- <h1>no</h1> -->",
            "<script>'<h1>'</script>",
            "<a title='<h1>'>x</a>",
            "<p title=\"a > <h1>\">x</p>",
        ] {
            assert_eq!(broken(&GOOD.replace("<p>", &format!("{extra}<p>"))), Vec::<&str>::new());
        }
        assert_eq!(broken(&GOOD.replace("alt=''", "title='alt='")), ["alt"]);
    }

    #[test]
    fn broken_html_does_not_panic() {
        for page in ["", "<", "<a", "<a ", "<a =", "<a b=\"", "<!--", "</", "<a é=é ü", "<é", "<a \u{2028}=x>", "a<b"] {
            check(page.as_bytes());
        }
    }
}
