# Copyright (c) 2026, Acube Innovations Pvt Ltd and contributors
# For license information, please see license.txt
"""Several steps at once, for a repair finished over the counter.

A phone whose fault is obvious and whose fix takes two minutes still had to
walk Booked in → Being looked at → Under repair → Ready: four dialogues for
one piece of work. `quick_advance` takes the steps a person ticked and applies
them in order.

What it must never do is invent a path. The legality rules live on the doctype
in `ALLOWED`, and these tests exist to make sure this endpoint keeps asking
them rather than growing a table of its own.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from a3_retail.a3_retail_service.doctype.service_job_card import state as st
from a3_retail.api import bookings as B


class TestTheRouteItWouldWalk(FrappeTestCase):
	"""`_route_through` decides everything before a single write happens."""

	def test_one_adjacent_step_is_just_that_step(self):
		route = B._route_through(st.OPEN, [st.UNDER_DIAGNOSIS], "")
		self.assertEqual(route, [st.UNDER_DIAGNOSIS])

	def test_two_ticks_in_order_walk_both(self):
		route = B._route_through(st.OPEN, [st.UNDER_DIAGNOSIS, st.IN_PROGRESS], "")
		self.assertEqual(route, [st.UNDER_DIAGNOSIS, st.IN_PROGRESS])

	def test_a_gap_between_ticks_is_walked_not_jumped(self):
		"""The status log has to stay readable: a repair that teleports from
		booked in to ready cannot be argued from in a warranty claim."""
		route = B._route_through(st.OPEN, [st.READY_FOR_DELIVERY], "")
		self.assertGreater(len(route), 1, "it should have walked, not jumped")
		self.assertEqual(route[-1], st.READY_FOR_DELIVERY)
		# every hop legal from the one before it
		current = st.OPEN
		for hop in route:
			self.assertIn(hop, st.next_statuses(current),
			              f"{current} → {hop} is not a transition the doctype allows")
			current = hop

	def test_a_tick_that_cannot_be_reached_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			B._route_through(st.CLOSED, [st.IN_PROGRESS], "")

	def test_delivery_is_never_a_tick(self):
		"""Handing over needs the customer's code, the accessories back and
		the balance settled. It is an action, not a status button."""
		with self.assertRaises(frappe.ValidationError):
			B._route_through(st.READY_FOR_DELIVERY, [st.DELIVERED], "")

	def test_the_ones_that_need_a_reason_still_need_one(self):
		for status in (st.ON_HOLD, st.CANCELLED, st.NOT_REPAIRABLE):
			with self.assertRaises(frappe.ValidationError):
				B._route_through(st.UNDER_DIAGNOSIS, [status], "")

	def test_with_a_reason_they_are_allowed(self):
		route = B._route_through(st.UNDER_DIAGNOSIS, [st.ON_HOLD], "waiting on a part")
		self.assertEqual(route, [st.ON_HOLD])

	def test_ticking_where_it_already_stands_does_nothing(self):
		with self.assertRaises(frappe.ValidationError):
			B._route_through(st.OPEN, [st.OPEN], "")

	def test_nothing_is_written_when_the_chain_is_refused(self):
		"""The whole selection is checked before the first set_status, so a
		bad third tick cannot leave the repair halfway."""
		import inspect
		source = inspect.getsource(B.quick_advance)
		route_at = source.index("_route_through(")
		write_at = source.index("set_status(")
		self.assertLess(route_at, write_at,
		                "the route has to be settled before anything is written")


class TestItKeepsAskingTheDoctype(FrappeTestCase):
	def test_it_holds_no_table_of_its_own(self):
		import inspect
		source = inspect.getsource(B._route_through)
		self.assertIn("st.next_statuses(current)", source)
		self.assertIn("st.path_to(current, status)", source)

	def test_every_route_it_builds_is_legal_from_anywhere(self):
		"""Walk the whole graph: for every pair the machine says is reachable,
		the route this builds must be accepted hop by hop."""
		for start in st.ALLOWED:
			for target in st.ALLOWED:
				if target in B.NOT_A_BUTTON or start == target:
					continue
				if not st.path_to(start, target):
					continue
				route = B._route_through(start, [target], "a reason")
				current = start
				for hop in route:
					self.assertIn(hop, st.next_statuses(current),
					              f"{start}→{target}: {current} cannot reach {hop}")
					current = hop
				self.assertEqual(current, target)
