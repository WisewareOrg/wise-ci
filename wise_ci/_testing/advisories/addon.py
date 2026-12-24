"""A mitmdump addon that answers each advisory service from the snapshot beside it; never shipped.

A request to an advisory path of an intercepted host is answered from `<host>/<path>` in this directory, or refused
with a 404 when no file is there; it is never forwarded. A POST is answered from the one file of its path, whatever its
body holds. A path ending `.gz` is answered from the file without that
suffix, gzipped on the fly, so the snapshot holds plain JSON. Every other request is forwarded untouched. With the
`capture` option set to a directory, the addon answers nothing: it forwards advisory requests to the live service
and writes each answer to `<capture>/<host>/<path>`, which is how the snapshot is renewed.

The one departure is osv-scanner's batch query, `POST api.osv.dev/v1/querybatch`, which answers its queries by
position. It is answered per query: a commit query from `v1/querybatch/commit/<sha>.json`, a package query from
`v1/querybatch/package/<ecosystem>/<name>/<version>.json`, each file holding that query's own result, and a query with
no file as `{}`, OSV's answer for a commit or package it does not know. Capturing writes each non-empty result to its
query's file.
"""

import gzip
import json
import re
from pathlib import Path

from mitmproxy import ctx, http
from mitmproxy.addonmanager import Loader

SNAPSHOT = Path(__file__).resolve().parent
ADVISORY_PATHS = {
    "pypi.org": re.compile(r"/pypi/[^/]+/[^/]+/json"),
    "vuln.go.dev": re.compile(r"/(index/(db|modules)|ID/[^/]+)\.json\.gz"),
    "registry.npmjs.org": re.compile(r"/-/npm/v1/security/(advisories/bulk|audits(/quick)?)"),
    "api.osv.dev": re.compile(r"/v1/vulns/[^/]+|/v1experimental/determineversion"),
}
GZIP = ".gz"
OSV_HOST = "api.osv.dev"
BATCH_PATH = "/v1/querybatch"
BATCH_DIRECTORY = Path(OSV_HOST) / "v1" / "querybatch"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")


class Advisories:
    """Answers advisory paths from the snapshot, or records them from the live service."""

    def load(self, loader: Loader) -> None:
        """Declare the `capture` option.

        Args:
            loader: mitmproxy's option loader.
        """
        loader.add_option("capture", str, "", "Directory to write live advisory answers into")

    def _advisory(self, flow: http.HTTPFlow) -> Path | None:
        """Find the snapshot path of an advisory request.

        Args:
            flow: The request's flow.

        Returns:
            The path relative to the snapshot, or None when the request is not an advisory request.
        """
        pattern = ADVISORY_PATHS.get(flow.request.pretty_host)
        path = flow.request.path.split("?", 1)[0]
        if pattern is None or not pattern.fullmatch(path):
            return None
        relative = Path(flow.request.pretty_host) / path.lstrip("/")
        return relative.with_suffix("") if relative.suffix == GZIP else relative

    @staticmethod
    def _query_file(query: object) -> Path | None:
        """Find the snapshot file of one batch query.

        Args:
            query: One element of the batch request's `queries`.

        Returns:
            The path relative to the snapshot, or None for a query of neither form or a name that is no path part.
        """
        if not isinstance(query, dict):
            return None
        commit = query.get("commit")
        package = query.get("package")
        if isinstance(commit, str) and NAME.fullmatch(commit):
            return BATCH_DIRECTORY / "commit" / f"{commit}.json"
        if isinstance(package, dict):
            parts = [package.get("ecosystem"), package.get("name"), query.get("version")]
            if all(isinstance(part, str) and NAME.fullmatch(part) for part in parts):
                ecosystem, name, version = parts
                return BATCH_DIRECTORY / "package" / str(ecosystem) / str(name) / f"{version}.json"
        return None

    def _queries(self, flow: http.HTTPFlow) -> list[Path | None] | None:
        """Read a batch request's queries.

        Args:
            flow: The request's flow.

        Returns:
            The snapshot file of each query in order, or None when the request is not a batch query.
        """
        if flow.request.pretty_host != OSV_HOST or flow.request.path.split("?", 1)[0] != BATCH_PATH:
            return None
        try:
            queries = json.loads(flow.request.get_text(strict=False) or "{}").get("queries", [])
        except (ValueError, AttributeError):
            return None
        return [self._query_file(query) for query in queries]

    def request(self, flow: http.HTTPFlow) -> None:
        """Answer an advisory request from the snapshot, unless capturing.

        Args:
            flow: The request's flow.
        """
        files = self._queries(flow)
        if files is not None:
            if not ctx.options.capture:
                results = [
                    json.loads((SNAPSHOT / file).read_bytes())
                    if file is not None and (SNAPSHOT / file).is_file()
                    else {}
                    for file in files
                ]
                body = json.dumps({"results": results}).encode()
                flow.response = http.Response.make(200, body, {"Content-Type": "application/json"})
            return
        relative = self._advisory(flow)
        if relative is None or ctx.options.capture:
            return
        file = SNAPSHOT / relative
        if file.is_file():
            body = file.read_bytes()
            if flow.request.path.split("?", 1)[0].endswith(GZIP):
                body = gzip.compress(body, mtime=0)
            flow.response = http.Response.make(200, body, {"Content-Type": "application/json"})
        else:
            flow.response = http.Response.make(404, b"not in the advisory snapshot", {"Content-Type": "text/plain"})

    def response(self, flow: http.HTTPFlow) -> None:
        """Write a live advisory answer into the capture directory, when capturing.

        Args:
            flow: The completed flow.
        """
        files = self._queries(flow)
        if files is not None and ctx.options.capture and flow.response is not None:
            for file, result in zip(files, json.loads(flow.response.content or b"{}").get("results", []), strict=False):
                if file is not None and result:
                    target = Path(ctx.options.capture) / file
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
            return
        relative = self._advisory(flow)
        if relative is None or not ctx.options.capture or flow.response is None:
            return
        target = Path(ctx.options.capture) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        body = flow.response.content or b""
        if flow.request.path.split("?", 1)[0].endswith(GZIP):
            body = gzip.decompress(body)
        target.write_bytes(body)


addons = [Advisories()]
