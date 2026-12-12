"""Remember the value at partition 1, offset 7 of `shipments`: the answer to question 2."""


async def setup(run, lc, lesson):
    recs = await lc.admin.read(run.topic("shipments"))
    for r in recs:
        if r["partition"] == 1 and r["offset"] == 7:
            run.seeded["value"] = r["value"].decode()
