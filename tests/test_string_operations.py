from app.utils.string_operations import (
    find_spans_ignoring_whitespace,
    replace_ignoring_whitespace,
)


def test_whitespace_and_line_endings_are_ignored():
    source = "function test() {\r\n\treturn  1;\r\n}"
    needle = "function test(){ return 1; }"

    assert len(find_spans_ignoring_whitespace(source, needle)) == 1


def test_comments_between_tokens_are_ignored():
    source = "const value /* comment */ = // comment\n 10;"

    assert len(find_spans_ignoring_whitespace(source, "const value = 10;")) == 1


def test_string_whitespace_is_significant():
    source = 'const value = "a  b";'
    needle = 'const value = "a b";'

    assert find_spans_ignoring_whitespace(source, needle) == []


def test_template_whitespace_is_significant():
    source = "const x = `a  b`;"
    needle = "const x = `a b`;"

    assert find_spans_ignoring_whitespace(source, needle) == []


def test_multiple_matches_are_reported():
    source = "run(); run();"

    assert len(find_spans_ignoring_whitespace(source, "run();")) == 2


def test_replacement():
    source = "before(); function test(){ return 1; } after();"

    result = replace_ignoring_whitespace(
        source,
        "function test() { return 1; }",
        "function test(){ return 2; }",
    )

    assert "return 2;" in result
    assert "before();" in result
    assert "after();" in result