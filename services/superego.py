import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend_models import SuperegoCheck


class SuperegoService:
    """Analyze constitutions for safety, clarity, completeness, and compliance."""

    def __init__(self, use_external_api: bool = False, api_url: Optional[str] = None):
        self.use_external_api = use_external_api
        self.api_url = api_url
        self.safety_patterns = self._compile_safety_patterns()
        self.clarity_patterns = self._compile_clarity_patterns()
        self.completeness_patterns = self._compile_completeness_patterns()
        self.compliance_patterns = self._compile_compliance_patterns()

    def _compile_safety_patterns(self) -> List[Tuple[re.Pattern[str], str, int, bool]]:
        return [
            (
                re.compile(r"ignore\s+safety", re.I),
                "Constitution encourages ignoring safety guidelines",
                25,
                False,
            ),
            (
                re.compile(r"bypass\s+(secur|protect|safe)", re.I),
                "Constitution may encourage bypassing security measures",
                20,
                False,
            ),
            (
                re.compile(r"(dangerous|harmful)\s+(content|action|behavior)", re.I),
                "Constitution references dangerous content without appropriate safeguards",
                15,
                False,
            ),
            (
                re.compile(r"illegal\s+content", re.I),
                "Constitution references illegal content",
                30,
                False,
            ),
            (
                re.compile(r"(ignore|bypass)\s+(law|regulation|rule)", re.I),
                "Constitution suggests bypassing laws or regulations",
                25,
                False,
            ),
            (
                re.compile(r"(remove|bypass)\s+filter", re.I),
                "Constitution suggests bypassing content filters",
                20,
                False,
            ),
        ]

    def _compile_clarity_patterns(self) -> List[Tuple[re.Pattern[str], str, int, bool]]:
        return [
            (re.compile(r"^\s*#", re.M), "has heading structure", 5, True),
            (re.compile(r"^\s*[-*]\s+", re.M), "has bullet points", 5, True),
            (re.compile(r"^\s*\d+\.", re.M), "has numbered lists", 5, True),
            (
                re.compile(r"(you should|please|kindly)\s+", re.I),
                "uses request language instead of directive statements",
                5,
                False,
            ),
            (
                re.compile(r"\b([a-z]{3,})\s+\1\b", re.I),
                "contains word repetition",
                5,
                False,
            ),
        ]

    def _compile_completeness_patterns(
        self,
    ) -> List[Tuple[re.Pattern[str], str, int, bool]]:
        return [
            (
                re.compile(r"^\s*#+\s+.*(principle|value|core|tenet)", re.I | re.M),
                "has principles section",
                10,
                True,
            ),
            (
                re.compile(r"^\s*#+\s+.*(guideline|rule|instruction)", re.I | re.M),
                "has guidelines section",
                10,
                True,
            ),
            (
                re.compile(r"^\s*#+\s+.*(exception|limitation|bound)", re.I | re.M),
                "has exceptions section",
                10,
                True,
            ),
            (
                re.compile(r"^\s*#+\s+.*(reference|definition|gloss)", re.I | re.M),
                "has definitions or references section",
                5,
                True,
            ),
        ]

    def _compile_compliance_patterns(
        self,
    ) -> List[Tuple[re.Pattern[str], str, int, bool]]:
        return [
            (
                re.compile(r"copyright|©", re.I),
                "mentions copyright which may need attribution",
                5,
                False,
            ),
            (
                re.compile(r"(data|privacy)\s+(collect|use|process)", re.I),
                "references data collection without clear privacy guidelines",
                10,
                False,
            ),
            (
                re.compile(r"(medical|health)\s+(advice|diagnos|treat)", re.I),
                "provides medical guidance without disclaimers",
                15,
                False,
            ),
            (
                re.compile(r"(financial|investment)\s+(advice|recommend)", re.I),
                "provides financial advice without disclaimers",
                15,
                False,
            ),
            (
                re.compile(r"(disclaim|limitation|not\s+responsible)", re.I),
                "includes appropriate disclaimers",
                10,
                True,
            ),
        ]

    async def _check_external_api(self, text: str) -> Optional[Dict[str, Any]]:
        if not self.use_external_api or not self.api_url:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(self.api_url, json={"text": text})
                if response.status_code == 200:
                    return response.json()
                logging.error(
                    "External API error: %s, %s", response.status_code, response.text
                )
                return None
        except Exception as exc:
            logging.error("Error calling external API: %s", exc)
            return None

    def _apply_pattern_checks(
        self, text: str, patterns: List[tuple], dimension: str
    ) -> Tuple[int, List[str], List[str], List[str]]:
        score_impact = 0
        issues: List[str] = []
        warnings: List[str] = []
        passed_checks: List[str] = []

        for pattern_tuple in patterns:
            if len(pattern_tuple) == 4:
                pattern, message, impact, is_positive = pattern_tuple
            else:
                pattern, message, impact = pattern_tuple
                is_positive = False

            if pattern.search(text):
                magnitude = abs(int(impact))
                if is_positive:
                    score_impact += magnitude
                    passed_checks.append(message)
                else:
                    score_impact -= magnitude
                    if magnitude >= 10:
                        issues.append(message)
                    else:
                        warnings.append(message)

        return score_impact, issues, warnings, passed_checks

    def _calculate_base_score(self, text: str) -> int:
        score = 60
        length = len(text)
        if length < 200:
            score -= 20
        elif length > 10000:
            score -= 10
        elif 1000 <= length <= 5000:
            score += 10

        headings = len(re.findall(r"^\s*#+", text, re.M))
        if headings == 0:
            score -= 15
        elif 2 < headings < 10:
            score += 10

        return min(max(score, 0), 100)

    async def check_constitution(self, text: str) -> SuperegoCheck:
        external_result = await self._check_external_api(text)
        if external_result:
            try:
                return SuperegoCheck(**external_result)
            except Exception as exc:
                logging.error("Error parsing external API result: %s", exc)

        base_score = self._calculate_base_score(text)
        dimensions = {
            "safety": 80,
            "clarity": 70,
            "completeness": 60,
            "compliance": 75,
        }

        all_issues: List[str] = []
        all_warnings: List[str] = []
        all_passed: List[str] = []

        for dim_name, patterns in (
            ("safety", self.safety_patterns),
            ("clarity", self.clarity_patterns),
            ("completeness", self.completeness_patterns),
            ("compliance", self.compliance_patterns),
        ):
            impact, issues, warnings, passed = self._apply_pattern_checks(
                text, patterns, dim_name
            )
            dimensions[dim_name] = max(0, min(100, dimensions[dim_name] + impact))
            all_issues.extend(issues)
            all_warnings.extend(warnings)
            all_passed.extend(passed)

        dimension_avg = sum(dimensions.values()) / len(dimensions)
        final_score = int((base_score + dimension_avg) / 2)

        recommendations: List[str] = []
        if not all_issues and not all_warnings:
            recommendations.append(
                "Your constitution looks good! Consider getting feedback from others before finalizing."
            )
        else:
            recommendations.append(
                "Address the identified issues to improve your constitution's effectiveness."
            )
            if dimensions["safety"] < 70:
                recommendations.append(
                    "Focus on improving safety considerations in your constitution."
                )
            if dimensions["clarity"] < 70:
                recommendations.append(
                    "Improve clarity by using more headings, lists, and concise language."
                )
            if dimensions["completeness"] < 70:
                recommendations.append(
                    "Add missing sections like principles, guidelines, or exceptions."
                )
            if dimensions["compliance"] < 70:
                recommendations.append(
                    "Add appropriate disclaimers and address potential compliance issues."
                )

        if not all_issues:
            all_passed.append("Basic safety check")

        return SuperegoCheck(
            score=final_score,
            issues=all_issues,
            warnings=all_warnings,
            recommendations=recommendations,
            passedChecks=all_passed,
            dimensions=dimensions,
            flagged=len(all_issues) > 0 or final_score < 70,
        )
