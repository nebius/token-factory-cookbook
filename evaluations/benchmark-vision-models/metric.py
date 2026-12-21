"""Adapt a saved answer to ParseBench's strict scoring protocol."""

from datetime import UTC, datetime
from importlib.metadata import version

from parse_bench.evaluation.layout_adapters.registry import register_pipeline_resolver
from parse_bench.evaluation.metrics.parse.next_metrics import compute_next_metrics
from parse_bench.inference.providers.parse._layout_utils import (
    build_layout_pages,
    items_to_markdown,
    parse_layout_blocks,
)
from parse_bench.schemas.parse_output import PageIR, ParseOutput
from parse_bench.schemas.pipeline import PipelineSpec
from parse_bench.schemas.pipeline_io import InferenceRequest, InferenceResult
from parse_bench.test_cases.loader import load_test_case

LAYOUT = "token-factory:openai-div-layout:"


def adapter(name):
    if name.startswith(LAYOUT):
        return PipelineSpec(
            pipeline_name=name, provider_name="openai", product_type="parse"
        )
    return None


if version("parse-bench") != "2.2.4":
    raise SystemExit("Run uv sync --locked to install the pinned scorer.")
register_pipeline_resolver(adapter)


def grade(folder, page, size, model, text):
    slug = page["id"]
    pdf = folder / f"{slug}.pdf"
    case = load_test_case(pdf, folder / f"{slug}.test.json", product_type_hint="parse")
    case.group = page["subset"]
    case.test_id = page["subset"] + "/" + page["source_id"]
    name, boxes, extra = model, [], {}
    if page["subset"] == "layout":
        items = parse_layout_blocks(text)
        text = items_to_markdown(items)
        boxes = build_layout_pages(items, *size, text, page_number=1, bbox_scale=1000)
        extra = {"model": model, "mode": "parse_with_layout", "bbox_scale": 1000}
        name = LAYOUT + model
    # The metric does not use timing. No calls are made by this adapter.
    stamp = datetime.fromtimestamp(0, tz=UTC)
    result = InferenceResult(
        request=InferenceRequest(
            example_id=case.test_id, source_file_path=str(pdf), product_type="parse"
        ),
        pipeline_name=name,
        product_type="parse",
        raw_output=extra,
        output=ParseOutput(
            example_id=case.test_id,
            pipeline_name=name,
            markdown=text,
            pages=[PageIR(page_index=0, markdown=text)],
            layout_pages=boxes,
        ),
        started_at=stamp,
        completed_at=stamp,
        latency_in_ms=0,
    )
    metrics = {
        m.metric_name: round(100 * m.value, 2)
        for m in compute_next_metrics(result, case)
    }
    return metrics[page["metric"]], metrics["formatting_v2"] if page[
        "subset"
    ] == "text" else None
