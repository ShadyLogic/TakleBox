"""Deterministic run resource guard tests; no network or real model."""

import unittest
from dataclasses import replace

from taklebox.core.budget import BudgetError, BudgetLimits, BudgetStop, RunBudget
from taklebox.core.contracts import TokenUsage


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class BudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.limits = BudgetLimits(
            max_turns=2,
            max_proposals=2,
            max_dispatches=2,
            max_total_tokens=100,
            max_output_tokens=20,
            max_context_bytes=50,
            max_result_bytes=30,
            min_dispatch_interval=1,
        )

    def budget(self, limits: BudgetLimits | None = None) -> RunBudget:
        return RunBudget(200, limits or self.limits, clock=self.clock)

    def test_reservation_is_cumulative_and_no_refund(self) -> None:
        budget = self.budget()
        deadline = budget.reserve_inference(
            context_bytes=50, input_token_bound=30, output_tokens=20
        )
        self.assertEqual(deadline, 115)
        budget.finish_inference(TokenUsage(1, 1))
        budget.reserve_inference(context_bytes=50, input_token_bound=30, output_tokens=20)
        budget.finish_inference(None)
        self.assertEqual(budget.usage().reserved_tokens, 100)
        self.assertEqual(budget.usage().reserved_input_tokens, 60)
        self.assertEqual(budget.usage().reserved_output_tokens, 40)
        self.assertEqual(budget.usage().turns, 2)
        self.assertIsNone(budget.usage().stop)
        with self.assertRaises(BudgetError) as error:
            budget.reserve_inference(context_bytes=1, input_token_bound=1, output_tokens=1)
        self.assertEqual(error.exception.reason, BudgetStop.TURNS)

    def test_tokens_exhausted_before_inference(self) -> None:
        budget = self.budget(replace(self.limits, max_total_tokens=51))
        budget.reserve_inference(context_bytes=1, input_token_bound=30, output_tokens=20)
        budget.finish_inference(TokenUsage(None, 0))
        with self.assertRaises(BudgetError) as error:
            budget.reserve_inference(context_bytes=1, input_token_bound=1, output_tokens=1)
        self.assertEqual(error.exception.reason, BudgetStop.TOKENS)
        self.assertEqual(budget.usage().turns, 1)
        self.assertEqual(budget.usage().reserved_tokens, 50)

    def test_missing_bound_or_invalid_usage_fail_closed(self) -> None:
        for bound in (None, 0, -1, True):
            with self.subTest(bound=bound):
                budget = self.budget()
                with self.assertRaises(BudgetError) as error:
                    budget.reserve_inference(
                        context_bytes=1, input_token_bound=bound, output_tokens=20
                    )
                self.assertEqual(error.exception.reason, BudgetStop.TOKEN_BOUND)
                self.assertEqual(budget.usage().turns, 0)
        for usage in (TokenUsage(31, 1), TokenUsage(1, 21), TokenUsage(True, 0)):
            with self.subTest(usage=usage):
                budget = self.budget()
                budget.reserve_inference(context_bytes=1, input_token_bound=30, output_tokens=20)
                with self.assertRaises(BudgetError) as error:
                    budget.finish_inference(usage)
                self.assertEqual(error.exception.reason, BudgetStop.INVALID_USAGE)
                self.assertEqual(budget.usage().reserved_tokens, 50)
                with self.assertRaises(BudgetError):
                    budget.record_proposals(1)

    def test_proposal_and_error_limits_include_refusals(self) -> None:
        budget = self.budget(replace(self.limits, max_consecutive_errors=2))
        budget.record_proposals(1)
        budget.record_error()
        budget.record_proposals(1)
        with self.assertRaises(BudgetError) as error:
            budget.record_error()
        self.assertEqual(error.exception.reason, BudgetStop.ERRORS)
        self.assertEqual(budget.usage().proposals, 2)
        self.assertEqual(budget.usage().dispatches, 0)
        budget = self.budget()
        with self.assertRaises(BudgetError) as error:
            budget.record_proposals(3)
        self.assertEqual(error.exception.reason, BudgetStop.PROPOSALS)
        self.assertEqual(budget.usage().proposals, 3)
        self.assertEqual(budget.usage().dispatches, 0)

    def test_rate_and_dispatch_boundaries(self) -> None:
        budget = self.budget()
        budget.record_proposals(1)
        self.assertEqual(budget.reserve_dispatch(), 115)
        budget.finish_dispatch(30)
        budget.record_success()
        budget.record_proposals(1)
        self.clock.now = 101
        budget.reserve_dispatch()
        budget.finish_dispatch(0)
        with self.assertRaises(BudgetError) as error:
            budget.check_dispatch()
        self.assertEqual(error.exception.reason, BudgetStop.DISPATCHES)
        self.assertEqual(budget.usage().dispatches, 2)
        self.clock.now = 100
        budget = self.budget()
        budget.record_proposals(1)
        budget.reserve_dispatch()
        budget.finish_dispatch(0)
        budget.record_proposals(1)
        self.clock.now = 100.999
        with self.assertRaises(BudgetError) as error:
            budget.check_dispatch()
        self.assertEqual(error.exception.reason, BudgetStop.RATE)
        self.clock.now = 102
        with self.assertRaises(BudgetError) as error:
            budget.reserve_dispatch()
        self.assertEqual(error.exception.reason, BudgetStop.RATE)
        self.assertEqual(budget.usage().dispatches, 1)

    def test_deadline_and_request_timeout(self) -> None:
        budget = RunBudget(105, self.limits, clock=self.clock)
        self.assertEqual(budget.deadline, 105)
        budget.record_proposals(1)
        self.assertEqual(budget.reserve_dispatch(), 105)
        self.clock.now = 105
        with self.assertRaises(BudgetError) as error:
            budget.finish_dispatch(0)
        self.assertEqual(error.exception.reason, BudgetStop.DEADLINE)
        self.assertEqual(budget.usage().dispatches, 1)
        self.clock.now = 100
        budget = self.budget(replace(self.limits, max_duration=10, request_timeout=2))
        self.assertEqual(budget.deadline, 110)
        self.assertEqual(
            budget.reserve_inference(context_bytes=1, input_token_bound=1, output_tokens=1),
            102,
        )
        self.clock.now = 102
        with self.assertRaises(BudgetError) as error:
            budget.finish_inference(None)
        self.assertEqual(error.exception.reason, BudgetStop.DEADLINE)
        self.assertEqual(budget.usage().reserved_tokens, 2)

    def test_context_and_result_size_limits(self) -> None:
        budget = self.budget()
        budget.check_context(50)
        with self.assertRaises(BudgetError) as error:
            budget.check_context(51)
        self.assertEqual(error.exception.reason, BudgetStop.CONTEXT_BYTES)
        budget = self.budget()
        budget.record_proposals(1)
        budget.reserve_dispatch()
        with self.assertRaises(BudgetError) as error:
            budget.finish_dispatch(31)
        self.assertEqual(error.exception.reason, BudgetStop.RESULT_BYTES)
        self.assertEqual(budget.usage().dispatches, 1)

    def test_cancellation_before_and_after_reservation(self) -> None:
        for dispatched in (False, True):
            with self.subTest(dispatched=dispatched):
                budget = self.budget()
                budget.record_proposals(1)
                if dispatched:
                    budget.reserve_dispatch()
                budget.cancel()
                with self.assertRaises(BudgetError) as error:
                    budget.check_dispatch()
                self.assertEqual(error.exception.reason, BudgetStop.CANCELLED)
                self.assertEqual(budget.usage().dispatches, int(dispatched))
                with self.assertRaises(BudgetError):
                    budget.record_success()

    def test_invalid_clock_and_operation_sequence(self) -> None:
        for invalid in (99.0, float("nan"), float("inf")):
            with self.subTest(invalid=invalid):
                self.clock.now = 100
                budget = self.budget()
                self.clock.now = invalid
                with self.assertRaises(BudgetError) as error:
                    budget.check()
                self.assertEqual(error.exception.reason, BudgetStop.CLOCK)
        self.clock.now = 100
        budget = self.budget()
        with self.assertRaises(BudgetError) as error:
            budget.reserve_dispatch()
        self.assertEqual(error.exception.reason, BudgetStop.INVALID_SEQUENCE)
        budget = self.budget()
        budget.reserve_inference(context_bytes=1, input_token_bound=1, output_tokens=1)
        with self.assertRaises(BudgetError) as error:
            budget.reserve_inference(context_bytes=1, input_token_bound=1, output_tokens=1)
        self.assertEqual(error.exception.reason, BudgetStop.INVALID_SEQUENCE)

    def test_error_reset_and_failed_reservation_retained(self) -> None:
        budget = self.budget()
        budget.reserve_inference(context_bytes=1, input_token_bound=10, output_tokens=5)
        budget.record_error()
        self.assertEqual(budget.usage().consecutive_errors, 1)
        self.assertEqual(budget.usage().reserved_tokens, 15)
        budget.record_proposals(1)
        budget.reserve_dispatch()
        budget.finish_dispatch(1)
        budget.record_success()
        self.assertEqual(budget.usage().consecutive_errors, 0)
        self.assertEqual(budget.usage().reserved_tokens, 15)

    def test_no_reusable_proposal_or_failed_dispatch_allowance(self) -> None:
        for count, reject in ((1, True), (2, False), (1, False)):
            with self.subTest(count=count, reject=reject):
                budget = self.budget()
                budget.record_proposals(count)
                if reject:
                    budget.record_error()
                elif count == 1:
                    budget.reserve_dispatch()
                    budget.finish_dispatch(0)
                self.clock.now = 102
                with self.assertRaises(BudgetError) as error:
                    budget.reserve_dispatch()
                self.assertEqual(error.exception.reason, BudgetStop.INVALID_SEQUENCE)
        budget = self.budget()
        budget.record_proposals(1)
        budget.reserve_dispatch()
        with self.assertRaises(BudgetError) as error:
            budget.record_error()
        self.assertEqual(error.exception.reason, BudgetStop.DISPATCH_FAILED)
        self.assertEqual(budget.usage().dispatches, 1)
        self.assertEqual(budget.usage().consecutive_errors, 1)
        with self.assertRaises(BudgetError):
            budget.record_proposals(1)

    def test_invalid_limits(self) -> None:
        for limits in (
            {"max_turns": 0},
            {"max_dispatches": -1},
            {"max_total_tokens": 0},
            {"max_output_tokens": True},
            {"min_dispatch_interval": 0},
            {"max_duration": float("nan")},
            {"request_timeout": float("inf")},
        ):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                replace(self.limits, **limits)
