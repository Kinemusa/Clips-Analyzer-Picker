from clips_hamcuu.analysis_output import build_analysis_document
from clips_hamcuu.schemas import AnalysisResult, AnalyzerInfo, ClipCandidate, SourceContext, SourceInfo, TranscriptLine


def test_complete_analysis_document_contains_full_transcript_and_timecodes():
    context = SourceContext(job_id="job1", source=SourceInfo(type="local", input="v.mp4", canonical_path_or_url="v.mp4", video_id="x", duration_seconds=300), transcript=[TranscriptLine(start=0, end=4, text="hello"), TranscriptLine(start=5, end=8, text="world")])
    result = AnalysisResult(job_id="job1", analyzer=AnalyzerInfo(mode="mock", provider="mock"), source=context.source, clips=[ClipCandidate(clip_index=1, title="moment", start_time=0, end_time=8, hook_time=5, transcript="hello world")])
    data = build_analysis_document(context, result)
    assert len(data["transcript"]) == 2
    assert data["transcript"][1]["start_timecode"] == "00:00:05.000"
    assert data["clips"][0]["hook_timecode"] == "00:00:05.000"
    assert data["clips"][0]["transcript_indexes"] == [0, 1]
    assert "width" not in data["source"]
    assert "render_settings" not in data
