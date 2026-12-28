# Trying out the API
 
This is the list of requests I use to check that the service works. Run them in order and compare what you get back with what's written under each one.
 
## Before you start
 
1. Make sure Docker Desktop is open and the Neo4j container is running (`docker ps` should show `neo4j-iam`).
2. Start the API from the project folder:
 
```powershell
uvicorn src.main:app --reload
```
 
3. Leave that terminal alone and open a second one for the commands below. The first one stays busy running the server.
 
If you'd rather click than type, open http://localhost:8000/docs. Every endpoint is there with a "Try it out" button. There's also a Postman version of this list in `docs/iam.postman_collection.json`, which you can import and run request by request.
 
One Windows thing: in PowerShell, write `curl.exe`, not `curl`. Plain `curl` is a shortcut to a different command and the requests won't work.
 
## 1. Is it alive?
 
```powershell
curl.exe http://localhost:8000/health
```
 
You should see `{"status":"ok"}`.
 
## 2. Load the sample data
 
```powershell
curl.exe -X POST http://localhost:8000/api/v1/iam/ingest -H "Content-Type: application/json" --data "@data/ingest_payload.json"
```
 
On an empty database this creates 22 nodes and 22 relationships (6 actors, 10 roles, 8 grants). The response also lists a circular group, `auditor_a` and `auditor_b`, which I put in the data on purpose.
 
Now send the exact same request again. This time it should report 0 nodes and 0 relationships created. That's how we know loading the same data twice doesn't create duplicates.
 
## 3. What can Khaled do?
 
```powershell
curl.exe http://localhost:8000/api/v1/iam/actors/urn:actor:intern_khaled/effective-permissions
```
 
You should get 5 permissions back. The important one is WRITE on `urn:resource:billing_db:table:invoices`, which Khaled gets through `intern` and then `finance_operator`. Each permission shows the chain of roles it came through. The others come from higher up the chain, so you can see inheritance working across several levels.
 
## 4. Circular roles
 
`auditor_a` and `auditor_b` inherit from each other, which is exactly the kind of thing that can make a naive program loop forever. Check that ours doesn't:
 
```powershell
curl.exe http://localhost:8000/api/v1/iam/actors/urn:actor:usr_2001/effective-permissions
curl.exe http://localhost:8000/api/v1/iam/conflicts/cycles
```
 
The first one should answer straight away with READ on the audit log, through `auditor_a` and then `auditor_b`. The second should list one group containing both auditor roles.
 
## 5. How does Khaled reach the invoices table?
 
```powershell
curl.exe "http://localhost:8000/api/v1/iam/paths?actor_urn=urn:actor:intern_khaled&resource_urn=urn:resource:billing_db:table:invoices"
```
 
There should be two paths. The short one gives WRITE. The longer one goes further up the role chain and gives READ. Keep the quotes around the whole address, or PowerShell will cut it at the `&`.
 
## 6. Bad requests
 
These are meant to fail, and the way they fail matters:
 
```powershell
curl.exe -i http://localhost:8000/api/v1/iam/actors/urn:actor:ghost/effective-permissions
curl.exe -i http://localhost:8000/api/v1/iam/actors/ghost/effective-permissions
```
 
The first asks about someone who doesn't exist and should come back as **404**. The second isn't a valid URN at all and should come back as **422**. The `-i` just makes curl show the status code.
 
## Same check without the API
 
If you only want to look at one person, the command line does it without the server:
 
```powershell
python -m src.cli audit-actor --urn urn:actor:intern_khaled
python -m src.cli audit-actor --urn urn:actor:intern_khaled --json
```
 
The second one prints the same thing as JSON.
 
## If something goes wrong
 
- **Connection refused:** the API isn't running. Go back to the first terminal and start it.
- **503 error:** the API is running but can't reach Neo4j. Check that the container is up.
- **Empty or strange results:** the data probably isn't loaded. Run step 2 again.
 
## Toxic combinations
 
Lists everyone who can both create and approve payments:
 
```powershell
curl.exe "http://localhost:8000/api/v1/iam/conflicts/toxic-combinations?rule_a=WRITE:urn:resource:billing_db:table:payments&rule_b=EXECUTE:urn:resource:billing_db:procedure:approve_payment"
```
 
With the sample data the only actor returned is `urn:actor:usr_1024`.
 
## Cross-team query (Neo4j Browser)
 
Every actor and the permission they hold on the resources Team 1 owns, following
`ASSIGNED_TO` and `INHERITS_FROM` up to a `GRANTS` edge:
 
```cypher
MATCH (a:Actor)-[:ASSIGNED_TO]->(:Role)-[:INHERITS_FROM*0..]->(:Role)-[g:GRANTS]->(r:Resource)
RETURN DISTINCT a.urn AS actor, g.action AS action, r.urn AS resource
ORDER BY resource, actor
```
 
Team 1's seed script (`python -m scripts.seed` in `edte-lineage-service`) creates the
`Resource` nodes; this service's ingest then attaches `GRANTS` to the same nodes.