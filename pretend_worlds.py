"""The pretend worlds (pretend.py), each about one fault seen in real play. # wall, . floor, S start, G goal, + energy,
* a shot, ^ costs energy; the other letters are told below each map."""
from dataclasses import replace

from pretend import Door, Fight, Prize, World

# (a) Ridley: the win costs energy and brings room for shots, and the way on is back past the start.
BOSS_PAYS = World("""
    ################################
    #G.D..S.......................B#
    ################################
    """, {"B": Fight(hits=8, hurts=2, prize=Prize(capacity=75)), "D": Door(capacity=85)}, junk=20)
BOSS_PAYS_NO_JUNK = replace(BOSS_PAYS, junk=0)

# (b) A boss that pays nothing but the sign that he is dead, which the door asks for.
BOSS_FLAG = replace(BOSS_PAYS, things={"B": Fight(hits=8, hurts=2, prize=Prize("dead")), "D": Door(items=("dead",))})
BOSS_FLAG_UNLISTED = replace(BOSS_FLAG, unlisted=("dead",))
BOSS_FLAG_UNLISTED_NO_JUNK = replace(BOSS_FLAG_UNLISTED, junk=0)

# (c) The key lies far away, with wide new ground behind it; its door is back beside the start.
FAR_KEY = World("""
    ########################################################
    #G.D..S.............................k..................#
    #####################################..................#
    #####################################..................#
    #####################################..................#
    #####################################..................#
    #####################################..................#
    ########################################################
    """, {"k": Prize("key"), "D": Door(items=("key",))})

# (d) A hard way through (W), then a boss only the strong beat. The weak get there first; the energy is far behind them,
# and nobody leaves the start without the key, so to --item-age it is all old ground.
WEAK_FIRST = World("""
    ##################################################
    #+........k.........^^....W......................#
    ##########S################......................#
    ###########################......................#
    ###########################......................#
    ###########################......................#
    ################################################B#
    ################################################G#
    ##################################################
    """, {"k": Prize("key"), "W": Fight(hits=12, hurts=1), "B": Fight(hits=8, hurts=6, prize=Prize("dead"))})
STRONG_FIRST = replace(WEAK_FIRST, energy=99)

# (e) Two bosses on two branches; the last door asks for both.
TWO_BOSSES = World("""
    ########################################
    #L.................S..................R#
    ###################D####################
    ###################G####################
    ########################################
    """, {"L": Fight(hits=8, hurts=2, prize=Prize("left")), "R": Fight(hits=8, hurts=2, prize=Prize("right")),
          "D": Door(items=("left", "right"))})

# (f) The door takes 5 shots, the way there is long, and FIRE wastes them.
SHOT_DOOR = World("""
    ################################################################################
    #*...S...............^...............^...............^...............^.......DG#
    ################################################################################
    """, {"D": Door(shots=5)}, capacity=5)
SHOT_DOOR_JUNK = replace(SHOT_DOOR, junk=20)

# (g) A wide dead end beside the only road, which is slow (each W is a hard way through) but open.
DEAD_END = World("""
    ########################################
    #G.W....W....W...S.....................#
    ##################.....................#
    ##################.....................#
    ##################.....................#
    ##################.....................#
    ##################.....................#
    ##################.....................#
    ########################################
    """, {"W": Fight(hits=12)})
NO_DEAD_END = replace(DEAD_END, map="""
    ####################
    #G.W....W....W...S.#
    ####################
    """)

# (h) The key's holders restart beyond a wall when they die, but appear on an empty screen, as every game over shows.
STARVED_RESTART = World("""
    ##############################
    #S...........................#
    #.^.^.^.^.^.^.^.^.^.^.^.^.^.^#
    #.^.^.^.^.^.^.^.^.^.^.^.^.^.^#
    #.^.^.^.^.^.^.^.^.^.^.^.^.^.^#
    #.^.^.^.^.^.^.^.^.^.^.^.^.^.##
    #.^.^.^.^.^.^.^.^.^.^.^.^.^Wk#
    ##############################
    #R..........................G#
    ##############################
    """, {"k": Prize("key"), "W": Fight(hits=12)}, energy=10, capacity=0, appears=45, restarts_at_r="key")
