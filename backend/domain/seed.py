from random import Random


def seed(conn):
    conn.execute(
        "INSERT INTO paper_types(code,name,note) VALUES ('PAPER-LIGHT','浅纹纸','浅色纸面读数相近，以揭纸样本校准断格') "
        "ON CONFLICT (code) DO NOTHING"
    )
    conn.execute(
        "INSERT INTO track_editions(code,class_name,gate,checkpoint,finish) "
        "VALUES ('LINE-F4','柳云循线作品', 'START','TURN','FINISH') ON CONFLICT DO NOTHING"
    )
    for label,node1,node2 in (("T-A","START","JUNCTION"),("T-B","JUNCTION","TURN"),("T-C","TURN","FINISH"),
                             ("T-D","JUNCTION","FINISH")):
        conn.execute(
            "INSERT INTO track_strokes(edition,tile,entry_node,exit_node) VALUES ('LINE-F4',%s,%s,%s) ON CONFLICT DO NOTHING",
            (label,node1,node2),
        )
    rand=Random(80)
    for i in range(64):
        bad=i>=32
        values=(rand.uniform(5,14),rand.uniform(.5,.9),rand.uniform(10,30),rand.randint(6,18)) if bad else (
            rand.uniform(.1,.6),rand.uniform(.08,.23),rand.uniform(62,86),rand.randint(1,5),
        )
        conn.execute(
            "INSERT INTO line_examples(code,longest_gap,light_fraction,contrast,edge_hops,broken) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(f"H-{i:02}",*values,bad),
        )
