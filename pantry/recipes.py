# Curated demonstration recipes. All listed ingredients are required.
RECIPES = [
    {'name':'Spinach egg rice bowl','time':15,'ingredients':['eggs','rice','spinach'],'steps':['Cook rice according to the package directions.','Cook the eggs and wilt the spinach in a pan.','Serve the eggs and spinach over the rice.']},
    {'name':'Tomato & egg skillet','time':20,'ingredients':['eggs','tomatoes','spinach'],'steps':['Chop and cook the tomatoes until softened.','Add spinach and cook until wilted.','Add the eggs and cook until firm.']},
    {'name':'Black bean rice bowl','time':15,'ingredients':['black beans','rice','tomatoes'],'steps':['Cook rice according to the package directions.','Drain and heat the beans, and warm the chopped tomatoes.','Serve the beans and tomatoes over the rice.']},
    {'name':'Spinach tomato omelet','time':10,'ingredients':['eggs','spinach','tomatoes'],'steps':['Whisk the eggs and chop the tomatoes.','Cook the tomatoes and spinach in a skillet.','Add eggs and cook until firm, then fold and serve.']},
    {'name':'Bean & egg breakfast bowl','time':12,'ingredients':['black beans','eggs','rice'],'steps':['Cook rice according to the package directions.','Drain and heat the beans.','Cook the eggs and serve over the rice and beans.']},
]
def normalize(value):
    return value.strip().casefold()
def matches(items, exclusions, max_time):
    available = {normalize(item.name) for item in items}
    excluded = [normalize(x) for x in exclusions.split(',') if x.strip()]
    return [r for r in RECIPES if all(normalize(i) in available for i in r['ingredients']) and not any(term in normalize(i) for i in r['ingredients'] for term in excluded) and (max_time is None or r['time'] <= max_time)][:5]
