"""Invented bills and insurer's papers for the bill checker's tests. Every clinic, patient, insurer and number is made
up (placeholder names, account numbers like XXXX-0000). Each case says what the checker must find."""
from __future__ import annotations

HEAD = "Placeholder Clinic\nStatement date: 12/01/2026\nPatient: Test Patient\nAccount: XXXX-0000\n\n"
EOB_HEAD = "Example Plan\nClaim: XXXX-0000-01\nPatient: Test Patient\n\n"


def bill(rows: str, total: str, tail: str = "", header: str = "Line Date Code Description Charge") -> str:
    return HEAD + header + "\n" + rows.strip("\n") + f"\nTotal charges {total}\n" + tail


def eob_csv(rows: str, total: str) -> str:
    return ("Example Plan,Explanation of benefits\nClaim: XXXX-0000-01\n"
            "Line,Date of service,Code,Service,Billed,Allowed,Plan paid,You owe\n" + rows.strip("\n") + f"\nTotal,,,,{total}\n")


CLEAN_ROWS = """
1 11/04/2026 99213 Office visit $150.00
2 11/04/2026 36415 Blood draw $20.00
3 11/04/2026 80053 Lab panel $80.00
"""
CLEAN_EOB = """
1,11/04/2026,99213,Office visit,$150.00,$100.00,$80.00,$20.00
2,11/04/2026,36415,Blood draw,$20.00,$12.00,$12.00,$0.00
3,11/04/2026,80053,Lab panel,$80.00,$50.00,$40.00,$10.00
"""
CLEAN_EOB_TOTAL = "$250.00,$162.00,$132.00,$30.00"

# name: (bill text, eob text or None, expected: {"adds_up", "kinds": [(kind, bill_lines, eob_lines)], ...})
CASES: dict[str, tuple[str, str | None, dict]] = {
    "clean_pair": (bill(CLEAN_ROWS, "$250.00", "Insurance paid $132.00\nAdjustments $88.00\nAmount due $30.00\n"),
                   eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL), {"adds_up": True, "kinds": []}),
    "clean_bill_alone": (bill(CLEAN_ROWS, "$250.00"), None, {"adds_up": True, "kinds": []}),
    "same_charge_twice": (bill(CLEAN_ROWS + "4 11/04/2026 36415 Blood draw $20.00\n", "$270.00"),
                          eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
                          {"adds_up": True, "kinds": [("same_charge_twice", [2, 4], [2])]}),
    "same_charge_twice_bill_alone": (bill(CLEAN_ROWS + "4 11/04/2026 36415 Blood draw $20.00\n", "$270.00"), None,
                                     {"adds_up": True, "kinds": [("same_charge_twice", [2, 4], [])]}),
    "quantity_times_price": (bill(CLEAN_ROWS + "4 11/04/2026 J1100 Injection, 3 x $10.00 $40.00\n", "$290.00"), None,
                             {"adds_up": True, "kinds": [("sum_does_not_add_up", [4], [])]}),
    "quantity_right": (bill(CLEAN_ROWS + "4 11/04/2026 J1100 Injection, 3 x $10.00 $30.00\n", "$280.00"), None,
                       {"adds_up": True, "kinds": []}),
    "summary_wrong": (bill(CLEAN_ROWS, "$250.00", "Insurance paid $132.00\nAdjustments $88.00\nAmount due $50.00\n"),
                      None, {"adds_up": True, "kinds": [("sum_does_not_add_up", [1, 2, 3], [])]}),
    "summary_with_previous_balance": (bill(CLEAN_ROWS, "$250.00", "Previous balance $10.00\nInsurance paid $132.00\n"
                                           "Adjustments $88.00\nAmount due $40.00\n"), None,
                                      {"adds_up": True, "kinds": []}),
    "billed_more_per_line": (bill("""
1 11/04/2026 99213 Office visit $150.00 $35.00
2 11/04/2026 36415 Blood draw $20.00 $0.00
3 11/04/2026 80053 Lab panel $80.00 $10.00
""", "$250.00", header="Line Date Code Description Charge You owe"),
        eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL), {"adds_up": True, "kinds": [("billed_more_than_owed", [1], [1])]}),
    "billed_more_in_all": (bill(CLEAN_ROWS, "$250.00", "Amount due $95.00\n"), eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
                           {"adds_up": True, "kinds": [("billed_more_than_owed", [1, 2, 3], [1, 2, 3])]}),
    "billed_less_is_not_flagged": (bill(CLEAN_ROWS, "$250.00", "Amount due $25.00\n"),
                                   eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL), {"adds_up": True, "kinds": []}),
    "missing_from_insurer": (bill(CLEAN_ROWS + "4 11/05/2026 99000 Specimen handling $15.00\n", "$265.00"),
                             eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
                             {"adds_up": True, "kinds": [("missing_from_insurer", [4], [])]}),
    "same_code_other_day_is_missing": (bill(CLEAN_ROWS + "4 11/09/2026 99213 Office visit $150.00\n", "$400.00"),
                                       eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
                                       {"adds_up": True, "kinds": [("missing_from_insurer", [4], [])]}),
    # the gate: lines that don't add up to the printed total stop everything, even an obvious repeat
    "bill_does_not_add_up": (bill(CLEAN_ROWS + "4 11/04/2026 36415 Blood draw $20.00\n", "$290.00"),
                             eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
                             {"adds_up": False, "kinds": [], "difference": 2000}),
    "bill_row_not_read": (bill(CLEAN_ROWS + "4 11/04/2026 36415 Blood draw 20 dollars\n", "$270.00"), None,
                          {"adds_up": False, "kinds": [], "difference": 2000, "unread_row": True}),
    "eob_does_not_add_up": (bill(CLEAN_ROWS + "4 11/05/2026 99000 Specimen handling $15.00\n", "$265.00"),
                            eob_csv(CLEAN_EOB, "$250.00,$162.00,$132.00,$40.00"),
                            {"adds_up": False, "kinds": []}),
    "no_printed_total": (HEAD + "Line Date Code Description Charge\n" + CLEAN_ROWS.strip() + "\n", None,
                         {"adds_up": False, "kinds": []}),
    "eob_without_totals": (bill(CLEAN_ROWS, "$250.00"),
                           "Line,Date of service,Code,Service,Billed,Allowed,Plan paid,You owe\n" + CLEAN_EOB.strip(),
                           {"adds_up": False, "kinds": []}),
    # odd formats
    "semicolon_csv_bill": ("Line;Date;Code;Description;Charge\n1;2026-11-04;99213;Office visit;150,00 \n", None,
                           {"adds_up": False, "kinds": []}),
    "semicolon_csv_bill_dot": ("Placeholder Clinic\nLine;Date;Code;Description;Charge\n1;2026-11-04;99213;Office visit;"
                               "$150.00\n2;2026-11-04;99213;Office visit;$150.00\nTotal;;;;$300.00\n", None,
                               {"adds_up": True, "kinds": [("same_charge_twice", [1, 2], [])]}),
    "tabs_no_line_numbers": (HEAD + "Date\tCode\tDescription\tCharge\n11/4/26\t99213\tOffice visit\t$150.00\n"
                             "11/4/26\t99213\tOffice visit\t$150.00\nTotal\t$300.00\n", None,
                             {"adds_up": True, "kinds": [("same_charge_twice", [1, 2], [])]}),
    "repeated_printed_numbers": (bill("""
1 11/04/2026 99213 Office visit $150.00
1 11/04/2026 36415 Blood draw $20.00
2 11/04/2026 80053 Lab panel 2 x $30.00 $80.00
""", "$250.00"), None, {"adds_up": True, "kinds": [("sum_does_not_add_up", [3], [])], "renumbered": True}),
    "credit_in_parentheses": (bill(CLEAN_ROWS + "4 11/04/2026 99999 Courtesy credit ($10.00)\n", "$240.00"), None,
                              {"adds_up": True, "kinds": []}),
    "modifier_matches_base_code": (bill(CLEAN_ROWS.replace("99213", "99213-25"), "$250.00"),
                                   eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL), {"adds_up": True, "kinds": []}),
    "bom_csv_bill": ("\ufeffLine,Date,Code,Description,Charge\n1,11/04/2026,99213,Office visit,$150.00\n"
                     "Total,,,,$150.00\n", None, {"adds_up": True, "kinds": []}),
    "usd_suffix_and_lowercase_code": (bill(CLEAN_ROWS.replace("$150.00", "150.00USD").replace("80053", "8005a"),
                                            "$250.00"),
                                       eob_csv(CLEAN_EOB.replace("80053", "8005A"), CLEAN_EOB_TOTAL),
                                       {"adds_up": True, "kinds": []}),
    "eob_text_not_csv": (bill(CLEAN_ROWS, "$250.00", "Amount due $30.00\n"),
                         EOB_HEAD + "Line Date Code Service Billed Allowed Plan paid You owe\n"
                         "1 11/04/2026 99213 Office visit $150.00 $100.00 $80.00 $20.00\n"
                         "2 11/04/2026 36415 Blood draw $20.00 $12.00 $12.00 $0.00\n"
                         "3 11/04/2026 80053 Lab panel $80.00 $50.00 $40.00 $10.00\n"
                         "Totals $250.00 $162.00 $132.00 $30.00\n", {"adds_up": True, "kinds": []}),
    "eob_text_with_columns_not_named": (bill(CLEAN_ROWS, "$250.00"),
                                        EOB_HEAD + "Line Date Code Service Billed Allowed Plan paid You owe\n"
                                        "1 11/04/2026 99213 Office visit $150.00 $100.00 $10.00 $5.00 $65.00 $20.00\n"
                                        "2 11/04/2026 36415 Blood draw $20.00 $12.00 $0.00 $0.00 $12.00 $0.00\n"
                                        "3 11/04/2026 80053 Lab panel $80.00 $50.00 $0.00 $0.00 $40.00 $10.00\n"
                                        "Totals $250.00 $162.00 $10.00 $5.00 $117.00 $30.00\n",
                                        {"adds_up": False, "kinds": []}),
    "empty_bill": ("", None, {"adds_up": False, "kinds": []}),
    "words_only": ("Thank you for choosing Placeholder Clinic.\nQuestions? Write to billing@example.invalid\n", None,
                   {"adds_up": False, "kinds": []}),
    "everything_at_once": (bill("""
1 11/04/2026 99213 Office visit $150.00 $30.00
2 11/04/2026 36415 Blood draw $20.00 $0.00
3 11/04/2026 36415 Blood draw $20.00 $0.00
4 11/04/2026 80053 Lab panel, 2 x $30.00 $80.00 $10.00
5 11/05/2026 99000 Specimen handling $15.00 $15.00
""", "$285.00", "Total you owe $55.00\n", header="Line Date Code Description Charge You owe"),
        eob_csv(CLEAN_EOB, CLEAN_EOB_TOTAL),
        {"adds_up": True, "kinds": [("same_charge_twice", [2, 3], [2]), ("sum_does_not_add_up", [4], []),
                                    ("billed_more_than_owed", [1], [1]), ("missing_from_insurer", [5], [])]}),
}
