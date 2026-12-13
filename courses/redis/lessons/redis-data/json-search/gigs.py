"""The gig catalogue. Each gig has a small "style" vector: how jazz, folk, electronic and
intimate it is (0 to 1), computed by the recommendations team."""

GIGS = [
    {"id": 1, "name": "Blue Note Trio", "genre": "jazz", "city": "Lisbon", "seats": 40, "style": [0.95, 0.05, 0.00, 0.80]},
    {"id": 2, "name": "Fado Night", "genre": "fado", "city": "Lisbon", "seats": 0, "style": [0.10, 0.95, 0.00, 0.90]},
    {"id": 3, "name": "Late Jazz Session", "genre": "jazz", "city": "Porto", "seats": 12, "style": [0.90, 0.10, 0.05, 0.85]},
    {"id": 4, "name": "Sold-out Swing", "genre": "jazz", "city": "Lisbon", "seats": 0, "style": [0.85, 0.00, 0.05, 0.40]},
    {"id": 5, "name": "Techno Warehouse", "genre": "electronic", "city": "Porto", "seats": 300, "style": [0.00, 0.00, 1.00, 0.10]},
    {"id": 6, "name": "Jazz Brunch", "genre": "jazz", "city": "Lisbon", "seats": 25, "style": [0.80, 0.15, 0.00, 0.95]},
    {"id": 7, "name": "Folk Roots", "genre": "folk", "city": "Braga", "seats": 60, "style": [0.15, 0.85, 0.00, 0.70]},
    {"id": 8, "name": "Big Band Gala", "genre": "jazz", "city": "Porto", "seats": 150, "style": [0.75, 0.05, 0.05, 0.20]},
    {"id": 9, "name": "Ambient Evening", "genre": "electronic", "city": "Lisbon", "seats": 80, "style": [0.10, 0.10, 0.85, 0.80]},
    {"id": 10, "name": "Fado Vadio", "genre": "fado", "city": "Porto", "seats": 30, "style": [0.05, 0.90, 0.00, 0.95]},
    {"id": 11, "name": "Electro Swing Party", "genre": "electronic", "city": "Lisbon", "seats": 200, "style": [0.50, 0.00, 0.80, 0.20]},
    {"id": 12, "name": "Jazz Piano Solo", "genre": "jazz", "city": "Braga", "seats": 18, "style": [0.92, 0.05, 0.00, 0.90]},
]
