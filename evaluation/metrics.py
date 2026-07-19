from dataclasses import dataclass

import jiwer


@dataclass(frozen=True, slots=True)
class EditStatistics:
    hits: int
    substitutions: int
    deletions: int
    insertions: int

    @property
    def reference_units(self) -> int:
        return self.hits + self.substitutions + self.deletions

    @property
    def hypothesis_units(self) -> int:
        return self.hits + self.substitutions + self.insertions

    @property
    def error_count(self) -> int:
        return self.substitutions + self.deletions + self.insertions

    @property
    def error_rate(self) -> float:
        if self.reference_units:
            return self.error_count / self.reference_units
        return 0.0 if self.error_count == 0 else float(self.error_count)

    def as_dict(self) -> dict[str, int | float]:
        return {
            "hits": self.hits,
            "substitutions": self.substitutions,
            "deletions": self.deletions,
            "insertions": self.insertions,
            "reference_units": self.reference_units,
            "hypothesis_units": self.hypothesis_units,
            "error_rate": self.error_rate,
        }


@dataclass(frozen=True, slots=True)
class NormalizedTextPair:
    strict_reference: str
    strict_hypothesis: str
    normalized_reference: str
    normalized_hypothesis: str
    semantic_normalized_reference: str
    semantic_normalized_hypothesis: str


@dataclass(frozen=True, slots=True)
class TextMetrics:
    strict_words: EditStatistics
    strict_characters: EditStatistics
    normalized_words: EditStatistics
    normalized_characters: EditStatistics
    semantic_normalized_words: EditStatistics
    semantic_normalized_characters: EditStatistics

    def as_dict(self) -> dict[str, object]:
        return {
            "strict_wer": self.strict_words.error_rate,
            "strict_cer": self.strict_characters.error_rate,
            "normalized_wer": self.normalized_words.error_rate,
            "normalized_cer": self.normalized_characters.error_rate,
            "semantic_normalized_wer": self.semantic_normalized_words.error_rate,
            "semantic_normalized_cer": self.semantic_normalized_characters.error_rate,
            "edit_statistics": {
                "strict_words": self.strict_words.as_dict(),
                "strict_characters": self.strict_characters.as_dict(),
                "normalized_words": self.normalized_words.as_dict(),
                "normalized_characters": self.normalized_characters.as_dict(),
                "semantic_normalized_words": self.semantic_normalized_words.as_dict(),
                "semantic_normalized_characters": self.semantic_normalized_characters.as_dict(),
            },
        }


def _word_statistics(references: list[str], hypotheses: list[str]) -> EditStatistics:
    if not references:
        return EditStatistics(0, 0, 0, 0)
    output = jiwer.process_words(references, hypotheses)
    return EditStatistics(
        hits=output.hits,
        substitutions=output.substitutions,
        deletions=output.deletions,
        insertions=output.insertions,
    )


def _character_statistics(references: list[str], hypotheses: list[str]) -> EditStatistics:
    if not references:
        return EditStatistics(0, 0, 0, 0)
    output = jiwer.process_characters(references, hypotheses)
    return EditStatistics(
        hits=output.hits,
        substitutions=output.substitutions,
        deletions=output.deletions,
        insertions=output.insertions,
    )


def calculate_pair_metrics(pair: NormalizedTextPair) -> TextMetrics:
    return calculate_corpus_metrics([pair])


def calculate_corpus_metrics(pairs: list[NormalizedTextPair]) -> TextMetrics:
    """Calculate corpus edit counts in one jiwer pass for each mode and unit."""

    strict_references = [pair.strict_reference for pair in pairs]
    strict_hypotheses = [pair.strict_hypothesis for pair in pairs]
    normalized_references = [pair.normalized_reference for pair in pairs]
    normalized_hypotheses = [pair.normalized_hypothesis for pair in pairs]
    semantic_references = [pair.semantic_normalized_reference for pair in pairs]
    semantic_hypotheses = [pair.semantic_normalized_hypothesis for pair in pairs]
    return TextMetrics(
        strict_words=_word_statistics(strict_references, strict_hypotheses),
        strict_characters=_character_statistics(strict_references, strict_hypotheses),
        normalized_words=_word_statistics(normalized_references, normalized_hypotheses),
        normalized_characters=_character_statistics(
            normalized_references,
            normalized_hypotheses,
        ),
        semantic_normalized_words=_word_statistics(semantic_references, semantic_hypotheses),
        semantic_normalized_characters=_character_statistics(
            semantic_references,
            semantic_hypotheses,
        ),
    )
