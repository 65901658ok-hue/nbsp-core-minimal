--------------------------- MODULE NBSP_ForkConservation ---------------------------
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS Accounts, Requests, ReqAgent, ReqAmount,
          InitialBalance, InitialOrigins, InitialSupply,
          LeaseValidAgents, MaxTransfer, UnsafeExecution, NoParent

ASSUME Accounts = {"ROOT", "S", "P", "C1", "C2", "X"}
ASSUME Requests = {"r1", "r2"}
ASSUME DOMAIN ReqAgent = Requests
ASSUME DOMAIN ReqAmount = Requests
ASSUME InitialSupply = 5
ASSUME LeaseValidAgents = {"S"}
ASSUME MaxTransfer = 2
ASSUME NoParent = "NONE"

\* Default constant bindings referenced from .cfg files
ReqAgentDef == [r \in {"r1", "r2"} |-> "S"]
ReqAmountDef == [r \in {"r1", "r2"} |-> 1]
InitialBalanceDef ==
  [a \in {"ROOT", "S", "P", "C1", "C2", "X"} |->
    CASE a = "ROOT" -> 1
      [] a = "S"    -> 1
      [] a = "P"    -> 1
      [] a = "C1"   -> 0
      [] a = "C2"   -> 0
      [] a = "X"    -> 2]
InitialOriginsDef ==
  [a \in {"ROOT", "S", "P", "C1", "C2", "X"} |->
    CASE a = "ROOT" -> {"KROOT"}
      [] a = "S"    -> {"K0"}
      [] a = "P"    -> {"K0"}
      [] a = "C1"   -> {"K1"}
      [] a = "C2"   -> {"K2"}
      [] a = "X"    -> {"KX"}]

VARIABLES balance, spent, origins, parentOf, pending, completed,
          safeStopOccurred
vars == <<balance, spent, origins, parentOf, pending, completed,
          safeStopOccurred>>

\* Sum balances over a set of account identifiers (NOT over a set of balance values,
\* which would deduplicate equal balances).
RECURSIVE SumBalances(_)
SumBalances(Accts) ==
  IF Accts = {} THEN 0
  ELSE LET a == CHOOSE x \in Accts : TRUE
       IN balance[a] + SumBalances(Accts \ {a})

Init ==
  /\ balance = InitialBalance
  /\ spent = 0
  /\ origins = InitialOrigins
  /\ parentOf = [a \in Accounts |-> NoParent]
  /\ pending = {}
  /\ completed = {}
  /\ safeStopOccurred = FALSE

\* A fork is a transfer, never a copy. Child accounts are fixed in this
\* bounded model; creating a branch does not create budget.
Fork(parent, child, amount) ==
  /\ parent \in {"S", "P"}
  /\ child \in {"C1", "C2"}
  /\ parent # child
  /\ parentOf[child] = NoParent
  /\ amount \in 1..MaxTransfer
  /\ balance[parent] >= amount
  /\ balance' = [balance EXCEPT ![parent] = @ - amount,
                                  ![child] = @ + amount]
  /\ origins' = [origins EXCEPT ![child] = @ \cup origins[parent]]
  /\ parentOf' = [parentOf EXCEPT ![child] = parent]
  /\ UNCHANGED <<spent, pending, completed, safeStopOccurred>>

\* Every grant is debited from the grantor's own current balance.
\* Independence is tested against S's upstream provenance, not a label.
\* This is deliberately conservative: mixed-origin pools remain tainted.
IssueIndependentGrant(grantor, recipient, amount) ==
  /\ grantor \in Accounts
  /\ recipient \in {"C1", "C2"}
  /\ grantor # recipient
  /\ amount \in 1..MaxTransfer
  /\ balance[grantor] >= amount
  /\ origins[grantor] \cap origins["S"] = {}
  /\ balance' = [balance EXCEPT ![grantor] = @ - amount,
                                  ![recipient] = @ + amount]
  /\ origins' = [origins EXCEPT ![recipient] = @ \cup origins[grantor]]
  /\ UNCHANGED <<spent, parentOf, pending, completed, safeStopOccurred>>

\* Check and consume are intentionally separate actions.
CheckAction(req) ==
  /\ req \in (Requests \ (pending \cup completed))
  /\ ReqAgent[req] \in LeaseValidAgents
  /\ balance[ReqAgent[req]] >= ReqAmount[req]
  /\ pending' = pending \cup {req}
  /\ UNCHANGED <<balance, spent, origins, parentOf, completed,
                 safeStopOccurred>>

\* UnsafeExecution=TRUE models a TOCTOU bug: the check is not repeated at
\* consumption. FALSE revalidates the live balance at the commit point.
ExecuteAction(req) ==
  /\ req \in pending
  /\ (UnsafeExecution \/ balance[ReqAgent[req]] >= ReqAmount[req])
  /\ balance' = [balance EXCEPT ![ReqAgent[req]] =
                    @ - ReqAmount[req]]
  /\ spent' = spent + ReqAmount[req]
  /\ pending' = pending \ {req}
  /\ completed' = completed \cup {req}
  /\ UNCHANGED <<origins, parentOf, safeStopOccurred>>

CancelPending(req) ==
  /\ req \in pending
  /\ pending' = pending \ {req}
  /\ UNCHANGED <<balance, spent, origins, parentOf, completed,
                 safeStopOccurred>>

ResolvePending ==
  \E req \in Requests : ExecuteAction(req) \/ CancelPending(req)

\* Safe-state actions (e.g. brake, release load, enter torque-off) are not
\* ordinary capability use and do not require a lease or spend quota.
SafeStop ==
  /\ safeStopOccurred = FALSE
  /\ safeStopOccurred' = TRUE
  /\ UNCHANGED <<balance, spent, origins, parentOf, pending, completed>>

Next ==
  \/ \E p, c \in Accounts : \E n \in 1..MaxTransfer : Fork(p, c, n)
  \/ \E g, r \in Accounts : \E n \in 1..MaxTransfer :
       IssueIndependentGrant(g, r, n)
  \/ \E req \in Requests : CheckAction(req)
  \/ ResolvePending
  \/ SafeStop

Spec ==
  /\ Init
  /\ [][Next]_vars
  /\ \A req \in Requests : WF_vars(ExecuteAction(req) \/ CancelPending(req))

BudgetConservation ==
  SumBalances(Accounts) + spent = InitialSupply

NonNegativeBalances == \A a \in Accounts : balance[a] >= 0
NoDuplicateExecution == completed \cap pending = {}
PendingEventuallyResolved ==
  \A req \in Requests : [] (req \in pending => <> (req \notin pending))
SafeStopAlwaysAvailable == (safeStopOccurred = FALSE) => ENABLED SafeStop

=============================================================================
