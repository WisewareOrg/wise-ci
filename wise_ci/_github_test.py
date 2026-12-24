"""Specifies the GitHub client: `request`, `next_page` and the event readers `event` and `pull_request`."""

import io
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from typing import NoReturn

import pytest

from wise_ci import _github
from wise_ci._runner import Verdict
from wise_ci._testing.github import pull_request_event, push_event, write_event

URL = "https://api.github.com/repos/x/y"
SENTINEL = "tok-secret-123"


class Reply:
    """A canned `urlopen` response, usable as a context manager; `status` and `headers` are public."""

    def __init__(self, status: int, body: bytes, headers: Message | None = None) -> None:
        """Hold the status, the raw body and the headers.

        Args:
            status: The HTTP status.
            body: The raw body.
            headers: The response headers, none when None.
        """
        self.status = status
        self.headers = headers or Message()
        self._body = io.BytesIO(body)

    def read(self, size: int = -1) -> bytes:
        """Read the body.

        Args:
            size: How many bytes to read, all when negative.

        Returns:
            The bytes read.
        """
        return self._body.read(size)

    def __enter__(self) -> "Reply":
        """Enter the response context.

        Returns:
            The response itself.
        """
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Leave the response context without suppressing an exception.

        Args:
            *exc_info: The exception details.
        """


def unreachable(_request: urllib.request.Request) -> NoReturn:
    """Answer as an unreachable host does.

    Args:
        _request: The request, ignored.

    Raises:
        urllib.error.URLError: Always.
    """
    raise urllib.error.URLError("boom")


def unparseable(_request: urllib.request.Request) -> Reply:
    """Answer 200 with a body that is not JSON.

    Args:
        _request: The request, ignored.

    Returns:
        The reply.
    """
    return Reply(200, b"<html>not json</html>")


def not_found(request: urllib.request.Request) -> NoReturn:
    """Answer 404 the way urllib delivers an error status.

    Args:
        request: The request.

    Raises:
        urllib.error.HTTPError: Always.
    """
    headers = Message()
    headers["X-Answer"] = "an-http-error-status"
    raise urllib.error.HTTPError(request.full_url, 404, "Not Found", headers, io.BytesIO(b'{"message": "x"}'))


def other_success(_request: urllib.request.Request) -> Reply:
    """Answer 204 with a body that is not JSON.

    Args:
        _request: The request.

    Returns:
        The reply.
    """
    headers = Message()
    headers["X-Answer"] = "a-success-status-other-than-200"
    return Reply(204, b"<html>not json</html>", headers)


FAILURES = [
    pytest.param(unparseable, f"cannot parse the reply from {URL}", id="unparseable-reply"),
    pytest.param(unreachable, f"cannot reach {URL}: boom", id="unreachable-host"),
]


class TestGithub:
    """The client over a mocked `urlopen`, with the environment from `isolated_env`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        """Mock `urlopen` so it records each request and answers as the case sets `answer`.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capsys: Captures what the client prints.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.requests: list[urllib.request.Request] = []
        self.answer: Callable[[urllib.request.Request], Reply] = lambda _request: Reply(200, b"{}")
        monkeypatch.setattr(urllib.request, "urlopen", self.urlopen)

    def urlopen(self, request: urllib.request.Request) -> Reply:
        """Record the request and answer it.

        Args:
            request: The request the client made.

        Returns:
            The case's answer.
        """
        self.requests.append(request)
        return self.answer(request)

    def test_a_200_returns_status_headers_and_parsed_body(self) -> None:
        """A 200 returns its status, its headers and its parsed body."""
        headers = Message()
        headers["ETag"] = "abc"
        self.answer = lambda _request: Reply(200, b'{"ok": true}', headers)

        status, reply_headers, body = _github.request(URL)

        assert status == 200, f"status was {status}"
        assert reply_headers["ETag"] == "abc", f"headers were {reply_headers}"
        assert body == {"ok": True}, f"body was {body}"

    @pytest.mark.parametrize(
        ("answer", "expected_status", "expected_header"),
        [
            pytest.param(not_found, 404, "an-http-error-status", id="an-http-error-status"),
            pytest.param(other_success, 204, "a-success-status-other-than-200", id="a-success-status-other-than-200"),
        ],
    )
    def test_a_non_200_returns_its_status_and_no_body(
        self, answer: Callable[[urllib.request.Request], Reply], expected_status: int, expected_header: str
    ) -> None:
        """A non-200 returns its status, its headers and no body, and does not exit.

        Args:
            answer: What `urlopen` does for the request.
            expected_status: The status the client returns.
            expected_header: The `X-Answer` header the reply carries.
        """
        self.answer = answer

        status, headers, body = _github.request(URL)

        assert status == expected_status, f"status was {status}, expected {expected_status}"
        assert headers["X-Answer"] == expected_header, f"headers were {headers}, expected X-Answer {expected_header}"
        assert body is None, f"body was {body}, expected None for a non-200"

    @pytest.mark.parametrize(("answer", "message"), FAILURES)
    def test_a_failed_call_exits_not_judged_naming_the_cause(
        self, answer: Callable[[urllib.request.Request], Reply], message: str
    ) -> None:
        """A reply that does not parse, or a host that cannot be reached, exits not judged and names the cause.

        Args:
            answer: What `urlopen` does for the request.
            message: The line the client prints.
        """
        self.answer = answer

        with pytest.raises(SystemExit) as stop:
            _github.request(URL)

        printed = self.capsys.readouterr()
        assert stop.value.code == Verdict.NOT_JUDGED, f"exit code was {stop.value.code}"
        assert message in printed.err, f"standard error was {printed.err!r}, expected {message!r}"

    @pytest.mark.parametrize(
        ("token", "authorization"),
        [
            pytest.param(SENTINEL, f"Bearer {SENTINEL}", id="a-token-is-sent-as-a-bearer"),
            pytest.param("", None, id="an-empty-token-sends-no-header"),
        ],
    )
    def test_the_token_decides_the_authorization_header(self, token: str, authorization: str | None) -> None:
        """A token is sent as a bearer and an empty token sends no `Authorization` header.

        Args:
            token: The token in the environment.
            authorization: The `Authorization` header sent, none when absent.
        """
        self.monkeypatch.setenv("GITHUB_TOKEN", token)

        _github.request(URL)

        assert self.requests[0].headers.get("Authorization") == authorization, (
            f"headers were {self.requests[0].headers}"
        )

    @pytest.mark.parametrize(("answer", "_message"), FAILURES)
    def test_a_failed_call_never_prints_the_token(
        self, answer: Callable[[urllib.request.Request], Reply], _message: str
    ) -> None:
        """With a token set, a failed call prints the token on neither stream.

        Args:
            answer: What `urlopen` does for the request.
            _message: The line the client prints, unused here.
        """
        self.monkeypatch.setenv("GITHUB_TOKEN", SENTINEL)
        self.answer = answer

        with pytest.raises(SystemExit):
            _github.request(URL)

        printed = self.capsys.readouterr()
        assert SENTINEL not in printed.out, "the token reached standard output"
        assert SENTINEL not in printed.err, "the token reached standard error"

    def test_a_payload_is_sent_as_the_request_body(self) -> None:
        """A `payload` is sent as the body of a `POST` request."""
        payload = b'{"query": "x"}'

        _github.request(URL, payload)

        sent = self.requests[0]
        assert sent.data == payload, f"the request body was {sent.data!r}, expected {payload!r}"
        assert sent.get_method() == "POST", f"the request method was {sent.get_method()}, expected POST"

    def test_the_accept_header_is_the_one_asked_for_and_defaults_to_the_json_api(self) -> None:
        """A call names its `Accept` header, and a call that does not sends GitHub's JSON media type."""
        _github.request(URL, accept="application/sarif+json")
        _github.request(URL)

        asked, defaulted = (sent.get_header("Accept") for sent in self.requests)
        assert asked == "application/sarif+json", f"the asked-for call sent Accept {asked!r}"
        assert defaulted == "application/vnd.github+json", f"the default call sent Accept {defaulted!r}"

    @pytest.mark.parametrize(
        ("link", "expected"),
        [
            pytest.param(
                '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=9>; rel="last"',
                "https://api.github.com/x?page=2",
                id="a-next-link-gives-its-url",
            ),
            pytest.param('<https://api.github.com/x?page=1>; rel="prev"', None, id="no-next-link-gives-none"),
        ],
    )
    def test_next_page_reads_the_link_header(self, link: str, expected: str | None) -> None:
        """A `Link` header with `rel="next"` gives its URL, and one without gives None.

        Args:
            link: The `Link` header's value.
            expected: The URL the reader returns, none when absent.
        """
        headers = Message()
        headers["Link"] = link

        assert _github.next_page(headers) == expected, f"next_page of {link!r} was not {expected!r}"

    def test_a_pull_request_payload_gives_the_pull_request(self) -> None:
        """A `pull_request` payload gives the pull request's number, head ref, head SHA and default branch."""
        write_event(self.tmp_path, self.monkeypatch, pull_request_event())

        found = _github.pull_request()

        assert found == _github.PullRequest(
            number=7, head_ref="task_7-a_branch", head_sha="abc123", default_branch="main"
        ), f"pull_request() was {found}"

    def test_a_payload_without_a_pull_request_gives_none(self) -> None:
        """A payload with no `pull_request` gives None."""
        write_event(self.tmp_path, self.monkeypatch, push_event())

        assert _github.pull_request() is None, "a push payload gave a pull request"

    def test_an_unset_event_path_gives_no_event(self) -> None:
        """A local run has no event file, so `event()` gives None."""
        self.monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)

        assert _github.event() is None, "event() was not None with GITHUB_EVENT_PATH unset"

    def test_an_unset_event_path_exits_a_pull_request_not_judged(self) -> None:
        """`pull_request()` needs an event, so with none it exits not judged as before."""
        self.monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)

        with pytest.raises(SystemExit) as stop:
            _github.pull_request()

        assert stop.value.code == Verdict.NOT_JUDGED, f"exit code was {stop.value.code}"

    def test_an_event_payload_file_gives_its_mapping(self) -> None:
        """The JSON object at `GITHUB_EVENT_PATH` is returned whole."""
        payload = pull_request_event()
        write_event(self.tmp_path, self.monkeypatch, payload)

        found = _github.event()

        assert found == payload, f"event() was {found}, expected the payload {payload}"

    @pytest.mark.parametrize(
        "arrange",
        [
            pytest.param(
                lambda directory, patcher: patcher.setenv("GITHUB_EVENT_PATH", str(directory / "no-such-event.json")),
                id="missing-file",
            ),
            pytest.param(lambda directory, patcher: write_event(directory, patcher, "not json"), id="not-json"),
        ],
    )
    def test_an_unreadable_event_exits_not_judged(self, arrange: Callable[[Path, pytest.MonkeyPatch], object]) -> None:
        """An event file that is missing or not JSON exits not judged.

        Args:
            arrange: Makes the event unreadable the case's way.
        """
        arrange(self.tmp_path, self.monkeypatch)

        with pytest.raises(SystemExit) as stop:
            _github.event()

        assert stop.value.code == Verdict.NOT_JUDGED, f"exit code was {stop.value.code}"
