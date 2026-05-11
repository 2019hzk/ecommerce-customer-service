class Parent:

    @classmethod
    def test(cls):
        if cls is Parent:
            print("Parent.test()")


class SubClass1(Parent):
    pass


class SubClass2(Parent):
    pass



def  main():
    # Parent.test()
    SubClass1.test()




if __name__ == '__main__':
    main()


