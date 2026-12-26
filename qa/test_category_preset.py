"""Synthetic catalogue API and data-preservation tests, mock DB only."""
import asyncio
from bson import ObjectId
from test_functional import qa, h, run, LATER
import service_categories

PATH = "/api/admin/categories/home-service-preset"

def test_taxonomy_has_distinct_explicit_metadata():
    rows=service_categories.home_service_categories()
    assert len(rows)==18
    assert len({x["name"].casefold() for x in rows})==18
    assert all(x["sub_services"] and x["description"] and x["icon"] for x in rows)
    assert all("price" not in x and "provider_id" not in x for x in rows)

def test_preset_only_admin(qa):
    assert qa.c.post(PATH).status_code==401
    for role in ("customer","provider"):
        assert qa.c.post(PATH,headers=h(qa.token(role))).status_code==403
    assert run(qa.db.categories.count_documents({}))==1

def test_install_preserves_legacy_and_creates_no_listings(qa):
    old=run(qa.db.categories.find_one({"_id":qa.category}))
    custom={"_id":ObjectId(),"name":"hOME cLEANING","description":"Existing custom label","sub_services":["Custom scope"]}
    run(qa.db.categories.insert_one(custom))
    admin=h(qa.token("admin"))
    response=qa.c.post(PATH,headers=admin)
    assert response.status_code==200,response.text
    assert response.json()=={"added":17,"existing":1,"preset_total":18}
    assert run(qa.db.categories.find_one({"_id":qa.category}))==old
    assert run(qa.db.categories.find_one({"_id":custom["_id"]}))==custom
    assert run(qa.db.services.count_documents({}))==1
    assert run(qa.db.bookings.count_documents({}))==1
    response=qa.c.post(PATH,headers=admin)
    assert response.json()=={"added":0,"existing":18,"preset_total":18}
    cats=qa.c.get("/api/categories").json()
    assert len(cats)==19
    assert next(x for x in cats if x["id"]==str(qa.category))["service_count"]==1
    assert all(x["service_count"]==0 for x in cats if x["id"]!=str(qa.category))

def test_repeat_concurrent_mock_install_no_duplicate(qa):
    async def both():
        return await asyncio.gather(service_categories.install_home_categories(qa.db),service_categories.install_home_categories(qa.db))
    results=run(both())
    assert sum(x["added"] for x in results)==18
    assert run(qa.db.categories.count_documents({}))==19

def test_new_category_real_provider_listing_search_and_booking(qa):
    assert qa.c.post(PATH,headers=h(qa.token("admin"))).status_code==200
    cat=next(x for x in qa.c.get("/api/categories").json() if x["name"]=="Plumbing & Water")
    assert qa.c.get("/api/services",params={"category_id":cat["id"]}).json()==[]
    payload={"title":"Fictional tap repair","description":"QA fixture","category_id":cat["id"],"price":150,"duration_minutes":30,"location":"QA City"}
    assert qa.c.post("/api/services",headers=h(qa.token("customer")),json=payload).status_code==403
    result=qa.c.post("/api/services",headers=h(qa.token("provider")),json=payload)
    assert result.status_code==200,result.text
    listing=result.json()
    assert listing["category_name"]=="Plumbing & Water"
    rows=qa.c.get("/api/services",params={"category_id":cat["id"],"search":"Fictional tap"}).json()
    assert len(rows)==1 and rows[0]["price"]==150
    assert next(r for r in qa.c.get("/api/categories").json() if r["id"]==cat["id"])["service_count"]==1
    booking=qa.c.post("/api/bookings",headers=h(qa.token("customer")),json={"service_id":listing["id"],"scheduled_date":LATER,"service_address":"Fictional address"})
    assert booking.status_code==200,booking.text
    assert booking.json()["payment_status"]=="unpaid"
    run(qa.db.services.update_one({"_id":ObjectId(listing["id"])},{"$set":{"is_active":False}}))
    assert qa.c.get("/api/services",params={"category_id":cat["id"]}).json()==[]
    assert next(r for r in qa.c.get("/api/categories").json() if r["id"]==cat["id"])["service_count"]==0

def test_direct_admin_matching_first_and_repeat_conflicts(qa):
    admin=h(qa.token("admin"))
    name="   HOME cleaning  "
    response=qa.c.post("/api/categories",headers=admin,json={"name":name,"description":"Existing custom detail"})
    assert response.status_code==200,response.text
    assert response.json()["id"]==str(service_categories.stable_id("Home Cleaning"))
    assert response.json()["name"]==name
    for variant in ["Home Cleaning","home cleaning","HOME CLEANING"]:
        duplicate=qa.c.post("/api/categories",headers=admin,json={"name":variant,"description":"Unwanted replacement"})
        assert duplicate.status_code==409,duplicate.text
    install=qa.c.post(PATH,headers=admin)
    assert install.json()=={"added":17,"existing":1,"preset_total":18}
    stored=run(qa.db.categories.find_one({"_id":service_categories.stable_id(name)}))
    assert stored["description"]=="Existing custom detail" and stored["name"]==name
    assert run(qa.db.categories.count_documents({}))==19

def test_preset_first_and_legacy_case_variants_reject_duplicates(qa):
    admin=h(qa.token("admin"))
    legacy_id=ObjectId()
    run(qa.db.categories.insert_one({"_id":legacy_id,"name":"  electrical & LIGHTING ","description":"Legacy"}))
    assert qa.c.post("/api/categories",headers=admin,json={"name":"Electrical & Lighting","description":"New"}).status_code==409
    assert qa.c.post(PATH,headers=admin).json()=={"added":17,"existing":1,"preset_total":18}
    assert qa.c.post("/api/categories",headers=admin,json={"name":"PLUMBING & WATER","description":"New"}).status_code==409
    assert run(qa.db.categories.find_one({"_id":legacy_id}))["description"]=="Legacy"
    assert run(qa.db.categories.count_documents({}))==19
    custom=qa.c.post("/api/categories",headers=admin,json={"name":"Unique fictional custom","description":"Non-preset label"})
    assert custom.status_code==200
    assert custom.json()["id"]!=str(service_categories.stable_id("Unique fictional custom"))

def test_racing_admin_and_preset_share_one_unique_id_even_when_both_check_absent(qa):
    """Force the two preflight reads to both observe absence before either insert."""
    from types import SimpleNamespace
    real=qa.db.categories
    query=service_categories.same_preset_name("Home Cleaning")
    async def race():
        both_read=asyncio.Event()
        read_count=0
        class BarrierCollection:
            async def find_one(self, selector, *args, **kw):
                nonlocal read_count
                observed=await real.find_one(selector,*args,**kw)
                if selector==query and read_count<2:
                    assert observed is None
                    read_count+=1
                    if read_count==2: both_read.set()
                    await asyncio.wait_for(both_read.wait(),timeout=2)
                return observed
            def __getattr__(self,name):return getattr(real,name)
        db=SimpleNamespace(categories=BarrierCollection())
        async def direct():
            try:
                await service_categories.insert_admin_category(db,{"name":"home CLEANING","description":"Custom QA"})
                return True
            except service_categories.CategoryNameConflict:
                return False
        installed,created=await asyncio.gather(service_categories.install_home_categories(db),direct())
        assert installed["added"]==(17 if created else 18)
        assert await real.count_documents(query)==1
        record=await real.find_one(query)
        assert record["_id"]==service_categories.stable_id("Home Cleaning")
        assert record["description"]==("Custom QA" if created else service_categories.home_service_categories()[0]["description"])
        assert await real.count_documents({})==19
    run(race())
