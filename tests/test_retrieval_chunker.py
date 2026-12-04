"""Structure-aware chunking: boundaries, line truthfulness and the size cap."""
import io

import pytest

from odessy.application.retrieval.chunker import CHUNK_CHARS, chunk_document

PYTHON = '''"""Module docstring."""

import os


@decorator
def first(value):
    """First helper."""
    return value + 1


class Widget:
    def render(self):
        return 'w'

    def draw(self):
        return 'd'


def last():
    return os.sep
'''

MARKDOWN = '''# Title

Intro paragraph.

## Setup

Run the installer.

## Usage

Call it twice.
'''


def truthful(text, chunk):
    """The quoted lines are the cited lines, exactly."""

    lines = text.splitlines(keepends=True)
    return ''.join(lines[chunk['start_line'] - 1:chunk['end_line']]) == chunk['text']


def test_python_chunks_follow_definitions_and_keep_their_names():
    chunks = chunk_document(PYTHON, suffix='.py')
    names = [chunk['symbol_name'] for chunk in chunks if chunk['symbol_name']]
    assert names == ['first', 'Widget', 'last']
    # Every chunk quotes its own line range, so a citation is literally true.
    assert all(truthful(PYTHON, chunk) for chunk in chunks)
    assert [chunk['seq'] for chunk in chunks] == list(range(len(chunks)))


def test_python_decorator_stays_with_its_function():
    chunks = chunk_document(PYTHON, suffix='.py')
    first = next(chunk for chunk in chunks if chunk['symbol_name'] == 'first')
    assert first['text'].startswith('@decorator')
    assert 'def first(value):' in first['text']


def test_python_methods_stay_inside_their_class():
    chunks = chunk_document(PYTHON, suffix='.py')
    widget = next(chunk for chunk in chunks if chunk['symbol_name'] == 'Widget')
    assert 'def render' in widget['text'] and 'def draw' in widget['text']


def test_module_level_code_is_its_own_chunk():
    chunks = chunk_document(PYTHON, suffix='.py')
    preamble = chunks[0]
    assert preamble['symbol_name'] is None
    assert 'import os' in preamble['text']


def test_unparsable_python_falls_back_instead_of_failing():
    text = 'def broken(:\n    pass\n'
    chunks = chunk_document(text, suffix='.py')
    assert chunks and all(truthful(text, chunk) for chunk in chunks)


def test_markdown_chunks_follow_headings():
    chunks = chunk_document(MARKDOWN, suffix='.md')
    # The document opens with a heading, so there is no untitled preamble.
    assert [chunk['symbol_name'] for chunk in chunks] == ['Title', 'Setup', 'Usage']
    assert chunks[1]['text'].startswith('## Setup')
    assert all(truthful(MARKDOWN, chunk) for chunk in chunks)


def test_markdown_text_before_the_first_heading_is_kept():
    chunks = chunk_document('intro only\n\n## Later\nbody\n', suffix='.md')
    assert [chunk['symbol_name'] for chunk in chunks] == [None, 'Later']
    assert chunks[0]['text'].startswith('intro only')


def test_a_definition_longer_than_the_cap_is_split_without_losing_its_name():
    body = '\n'.join(f'    value_{index} = {index}' for index in range(400))
    text = f'def huge():\n{body}\n'
    chunks = chunk_document(text, suffix='.py')
    assert len(chunks) > 1
    assert {chunk['symbol_name'] for chunk in chunks} == {'huge'}
    assert all(chunk['chars'] <= CHUNK_CHARS for chunk in chunks)
    assert all(truthful(text, chunk) for chunk in chunks)


def test_plain_text_windows_stay_on_line_boundaries():
    text = '\n'.join(f'line {index} ' + 'x' * 60 for index in range(200))
    chunks = chunk_document(text, suffix='.txt')
    assert len(chunks) > 1
    assert all(truthful(text, chunk) for chunk in chunks)
    # A window never starts or ends mid-line, which the old fixed character cut did.
    assert all(chunk['text'].startswith('line ') for chunk in chunks[:-1])


def test_empty_document_has_no_chunks():
    assert chunk_document('', suffix='.py') == []
    assert chunk_document('   \n\n', suffix='.md') == []


@pytest.mark.parametrize('separator', ['\f', '\v', '\x85', '\u2028', '\u2029'])
@pytest.mark.parametrize('newline', ['\n', '\r\n', '\r'])
def test_python_citations_use_physical_source_lines(separator, newline):
    text = newline.join([f'# control {separator} character', 'def needle():',
                         '    return 42', ''])
    chunks = chunk_document(text, suffix='.py')
    lines = io.StringIO(text, newline='').readlines()
    function = next(chunk for chunk in chunks if chunk['symbol_name'] == 'needle')
    assert function['start_line'] == 2
    assert function['end_line'] == 3
    assert function['text'] == ''.join(lines[1:3])
    assert all(''.join(lines[chunk['start_line'] - 1:chunk['end_line']]) == chunk['text']
               for chunk in chunks)
