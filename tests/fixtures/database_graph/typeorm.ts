import { Entity, Column } from "typeorm";

@Entity("invoices")
export class Invoice {
  @Column({ primary: true })
  id: number;

  @Column()
  status: string;
}
