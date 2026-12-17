"""The eight scripted US customer service cases (synthetic people).

hours_ago / response_after / resolved_after / escalated_after are hours. Conversation rows:
(hours after creation, channel, direction, inquiry type, summary, next action)."""

C, A, S = "Complaint Inquiry", "Account Question", "Service Request"

SCENARIOS = [
    dict(scenario="1. Incorrect billing amount", customer="Olivia Bennett", state="CA", account="Residential",
         associate=4, category="Billing Dispute", priority="Medium", complaint=True, channel="Phone",
         subject="Billed $129.99 instead of $89.99",
         description="November invoice shows $129.99; the agreed plan price is $89.99 per month.",
         outcome="Corrected invoice and $40.00 credit", root_cause="Promotional discount not carried to renewal",
         resolution="Confirmed the missed discount, credited $40.00 and reissued the invoice at $89.99.",
         hours_ago=520, response_after=0.1, resolved_after=26,
         conversation=[
             (0, "Phone", "Inbound", C, "Customer: 'My bill is $129.99 but I was promised $89.99.' Associate: "
              "'I am sorry for the surprise. I will compare your invoice with your plan agreement and register "
              "this as a billing complaint.' Identity verified.", "Check plan agreement"),
             (0.1, "Email", "Outbound", C, "Sent ticket number, the amount under review and a 72-hour target.",
              "Billing review"),
             (26, "Phone", "Outbound", C, "Associate: 'The discount was missed at renewal. I applied a $40.00 "
              "credit and sent a corrected invoice.' Customer: 'Great, thank you for fixing it quickly.'",
              "Check next invoice")],
         followups=[(96, "Phone", "Confirm the $40.00 credit appears", "Customer sees the credit on the account.")],
         feedback=(5, "Billing", "Clear explanation and the credit showed up right away.")),
    dict(scenario="2. Refund for cancelled service", customer="Marcus Whitfield", state="TX",
         account="Small Business", associate=5, category="Refund Request", priority="Medium", complaint=True,
         channel="Email", subject="$240.00 prepaid refund not received",
         description="Service cancelled two weeks ago; $240.00 prepaid balance has not been refunded.",
         outcome="Refund to original card", root_cause="Refund not triggered at cancellation",
         resolution="Issued the $240.00 refund to the original card; posting takes 5-10 business days.",
         hours_ago=410, response_after=3, resolved_after=50,
         conversation=[
             (0, "Email", "Inbound", C, "Customer: 'I cancelled two weeks ago and still have not received my "
              "$240.00.'", "Verify cancellation date"),
             (3, "Email", "Outbound", C, "Associate: 'I have confirmed your cancellation and opened a refund "
              "request. You will hear from us within three days.'", "Submit refund"),
             (50, "Email", "Outbound", C, "Confirmed the $240.00 refund with transaction date and the 5-10 "
              "business day bank posting window.", "Follow up after posting window")],
         followups=[(290, "Email", "Confirm the refund posted", "Customer confirmed the refund arrived.")],
         feedback=(4, "Resolution Quality", "Refund arrived, but I should not have had to ask.")),
    dict(scenario="3. Delayed order", customer="Denise Alvarez", state="NY", account="Residential", associate=6,
         category="Delayed Order", priority="Medium", complaint=True, channel="Live Chat",
         subject="Router order six days late",
         description="Replacement router was due six days ago and tracking has not moved.",
         outcome="Delivery date or new shipment", root_cause="Carrier delay at regional hub",
         resolution="Shipped a new unit by expedited service and credited the $12.95 shipping fee.",
         hours_ago=300, response_after=0.05, resolved_after=70,
         conversation=[
             (0, "Live Chat", "Inbound", C, "Customer: 'My router was supposed to arrive last week.' Associate: "
              "'I am checking tracking now. It has been stuck at the carrier hub.'", "Open carrier trace"),
             (0.05, "Live Chat", "Outbound", C, "Gave the ticket number and promised an update by phone.",
              "Call with carrier result"),
             (48, "Phone", "Outbound", C, "Carrier could not locate the parcel. Offered an expedited replacement "
              "and a shipping credit; customer accepted.", "Ship replacement")],
         followups=[(120, "Phone", "Confirm delivery of the replacement", "Router delivered and working.")],
         feedback=(4, "Response Speed", "Good updates once I got in touch.")),
    dict(scenario="4. Cannot access account", customer="Raymond Okafor", state="FL", account="Small Business",
         associate=7, category="Account Access", priority="High", complaint=True, channel="Phone",
         subject="Locked out of account before payroll",
         description="Customer is locked out; reset emails go to an address that no longer exists.",
         outcome="Regain access today", root_cause="Outdated email address on file",
         resolution="Verified identity with two factors, updated the email and confirmed a successful sign-in.",
         hours_ago=200, response_after=0.2, resolved_after=3,
         conversation=[
             (0, "Phone", "Inbound", A, "Customer: 'I am locked out and need my account for payroll today.' "
              "Associate: 'I can help. First I need to verify your identity; I will never ask for your password.'",
              "Verify identity"),
             (0.2, "Phone", "Outbound", A, "Called back on the number on file, completed verification and "
              "updated the sign-in email.", "Send reset link"),
             (3, "Email", "Outbound", A, "Sent reset link and security tips; customer signed in successfully.",
              None)],
         followups=[(26, "Email", "Check that sign-in still works", "Customer confirmed access.")],
         feedback=(5, "Agent Courtesy", "Calm, careful and quick.")),
    dict(scenario="5. Subscription cancellation", customer="Hannah Sorensen", state="WA", account="Residential",
         associate=8, category="Cancellation", priority="Medium", complaint=True, channel="Live Chat",
         subject="Cancel premium subscription",
         description="Customer wants to cancel the premium subscription at the end of the billing cycle.",
         outcome="Written confirmation, no further charges", root_cause="Price no longer fits budget",
         resolution="Offered a lower tier once, respected the decline and cancelled effective at cycle end.",
         hours_ago=150, response_after=0.05, resolved_after=1,
         conversation=[
             (0, "Live Chat", "Inbound", S, "Customer: 'Please cancel my premium plan.' Associate: 'I can do "
              "that. Would a $19 basic plan help, or should I proceed?' Customer: 'Please cancel.'",
              "Process cancellation"),
             (0.05, "Live Chat", "Outbound", S, "Cancelled at cycle end; confirmed no further charges.", None),
             (1, "Email", "Outbound", S, "Emailed written confirmation with the service end date.", None)],
         followups=[(72, "Email", "Confirm the confirmation was received", "Received, thank you.")],
         feedback=(4, "Agent Courtesy", "No pushy sales, which I appreciated.")),
    dict(scenario="6. Dissatisfied with support", customer="Gregory Palmer", state="IL", account="Enterprise",
         associate=4, category="Service Quality", priority="High", complaint=True, channel="Phone",
         subject="Third time explaining the same problem",
         description="Customer is upset after repeating the same issue to three associates.",
         outcome="One named owner and a clear plan", root_cause="Call notes missing at hand-off",
         resolution="Assigned a single owner, documented the history and fixed the original sync setting.",
         hours_ago=120, response_after=1, resolved_after=20,
         conversation=[
             (0, "Phone", "Inbound", C, "Customer: 'This is the third time I am explaining this.' Associate: "
              "'You should not have to. I have your history open and I will own this case to the end.'",
              "Review all earlier contacts"),
             (1, "Email", "Outbound", C, "Sent a written summary of the problem, the owner's name and the plan.",
              "Fix sync setting"),
             (20, "Phone", "Outbound", C, "Walked through the fix; customer tested it during the call.",
              "Supervisor courtesy call")],
         followups=[(44, "Phone", "Courtesy call after service recovery",
                     "Customer accepts the apology and will monitor.")],
         feedback=(2, "Response Speed", "Fixed now, but it took far too many contacts.")),
    dict(scenario="7. Service update request", customer="Priyanka Iyer", state="GA", account="Small Business",
         associate=5, category="Service Update", priority="Low", complaint=True, channel="Email",
         subject="When will the bandwidth upgrade be live?",
         description="Customer requests the activation date of an ordered bandwidth upgrade.",
         outcome="Confirmed date", root_cause="Upgrade queued for provisioning",
         resolution="Provisioning completed; confirmed the new speed with the customer.",
         hours_ago=30, response_after=2, resolved_after=26,
         conversation=[
             (0, "Email", "Inbound", S, "Customer asked when the ordered upgrade will be active.",
              "Ask provisioning"),
             (2, "Email", "Outbound", S, "Associate: 'Your upgrade is scheduled. I will confirm the activation "
              "time by phone.'", "Call with date"),
             (26, "Phone", "Outbound", S, "Associate: 'The upgrade is live. Could you run a speed test with me?' "
              "Customer confirmed the new speed.", "Check again in two days")],
         followups=[(52, "Phone", "Check the upgraded speed is holding", None)],
         feedback=(4, "Response Speed", "Live within about a day and someone tested it with me.")),
    dict(scenario="8. Escalation to supervisor", customer="Walter Jennings", state="TX", account="Enterprise",
         associate=2, category="Technical Issue", priority="Critical", complaint=True, channel="Phone",
         subject="Service outage at main office, supervisor requested",
         description="Full service outage at the main office affecting 40 users; customer asks for a supervisor.",
         outcome="Restore service and a written incident summary", root_cause="Failed firmware push to the gateway",
         resolution="Rolled back the gateway firmware, restored service and sent the incident summary.",
         hours_ago=75, response_after=0.25, resolved_after=6,
         escalation="Outage affecting 40 users; customer requested a supervisor", escalated_after=0.3,
         conversation=[
             (0, "Phone", "Inbound", C, "Customer: 'Our whole office is down. I want a supervisor.' Associate: "
              "'I am escalating this as Critical now and a supervisor will join within 15 minutes.'",
              "Escalate to supervisor"),
             (0.25, "Phone", "Outbound", C, "Supervisor took ownership, opened an engineering bridge and agreed "
              "30-minute updates.", "Engineering rollback"),
             (6, "Phone", "Outbound", C, "Service restored and verified with the office manager.",
              "Send incident summary")],
         followups=[(30, "Email", "Send written incident summary", "Summary received and accepted."),
                    (98, "Phone", "Confirm the service has stayed stable", None)],
         feedback=(4, "Resolution Quality", "Serious outage, but the supervisor kept us informed.")),
]
